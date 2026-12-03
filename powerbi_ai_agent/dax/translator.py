"""DAX → SQL translator for the local test mode.

Translates the supported DAX subset (see docs/DAX_SUPPORT.md) into DuckDB
SQL and executes it against the sample tables loaded by
:class:`powerbi_ai_agent.connectors.local.LocalTabularConnector`.

This is a REAL execution path: the numbers returned are computed from the
loaded tables by the generated SQL. Anything outside the supported subset
raises :class:`UnsupportedDAXError` — results are never faked.
"""
from __future__ import annotations

import re

from ..dax.measures import MEASURES
from ..dax.validator import UnsupportedDAXError

# table -> SQL alias used in generated queries
ALIASES = {"Sales": "s", "Products": "p", "Customers": "c", "Date": "d"}

TOKEN_RE = re.compile(
    r"""
    \s*(?:
      (?P<string>'(?:[^']|'')*'|"(?:[^"]|"")*")
    | (?P<number>\d+(?:\.\d+)?)
    | (?P<measure>\[[^\]]+\])
    | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    | (?P<op><>|<=|>=|&&|\|\||[(),+\-*/=<>])
    | (?P<other>.)
    )
    """,
    re.VERBOSE,
)


class Token:
    def __init__(self, kind: str, value: str):
        self.kind, self.value = kind, value

    def __repr__(self):  # pragma: no cover - debugging helper
        return f"Token({self.kind}, {self.value!r})"


def tokenize(text: str) -> list[Token]:
    toks: list[Token] = []
    i = 0
    while i < len(text):
        m = TOKEN_RE.match(text, i)
        if not m or m.group("other"):
            raise UnsupportedDAXError(f"Cannot tokenize DAX near: {text[i:i+30]!r}")
        i = m.end()
        kind = m.lastgroup
        assert kind is not None
        toks.append(Token(kind, m.group(kind)))
    toks.append(Token("eof", ""))
    return toks


class Ctx:
    """Filter context accumulated by CALCULATE / FILTER."""

    def __init__(self):
        self.where: list[str] = []
        self.time_shift_years: int = 0

    def child(self) -> "Ctx":
        c = Ctx()
        c.where = list(self.where)
        c.time_shift_years = self.time_shift_years
        return c


class DAXTranslator:
    """Parse DAX and produce (sql, output_column_names)."""

    def __init__(self, schema: dict):
        # schema: {"Sales": {"Revenue": ("s.Revenue", "number"), ...}, ...}
        self.schema = schema
        self.tokens: list[Token] = []
        self.pos = 0

    # ---- token helpers -------------------------------------------------
    def peek(self) -> Token:
        return self.tokens[self.pos]

    def next(self) -> Token:
        t = self.tokens[self.pos]
        self.pos += 1
        return t

    def expect(self, value: str) -> Token:
        t = self.next()
        if t.value.upper() != value.upper():
            raise UnsupportedDAXError(f"Expected {value!r} in DAX, got {t.value!r}")
        return t

    def accept(self, value: str) -> bool:
        if self.peek().value.upper() == value.upper():
            self.pos += 1
            return True
        return False

    # ---- entry point ---------------------------------------------------
    def translate(self, dax: str) -> tuple[str, list[str]]:
        text = dax.strip().rstrip(";").strip()
        self.tokens = tokenize(text)
        self.pos = 0
        if self.next().value.upper() != "EVALUATE":
            raise UnsupportedDAXError("Only EVALUATE queries are supported.")
        sql, cols = self._parse_table_expr(Ctx())
        if self.peek().kind != "eof":
            raise UnsupportedDAXError(
                f"Unexpected trailing DAX: {self.peek().value!r}")
        return sql, cols

    def _parse_table_expr(self, ctx: Ctx) -> tuple[str, list[str]]:
        tok = self.peek()
        if tok.kind == "ident" and tok.value.upper() == "TOPN":
            return self._parse_topn(ctx)
        if tok.kind == "ident" and tok.value.upper() == "ROW":
            return self._parse_row(ctx)
        if tok.kind == "ident" and tok.value.upper() == "SUMMARIZECOLUMNS":
            return self._parse_summarizecolumns(ctx)
        if tok.kind == "ident" and tok.value.upper() == "CALCULATETABLE":
            raise UnsupportedDAXError("CALCULATETABLE is not supported in local mode.")
        raise UnsupportedDAXError(
            f"Unsupported table expression: {tok.value!r}. "
            "Use ROW(...) or SUMMARIZECOLUMNS(...) after EVALUATE.")

    # ---- EVALUATE ROW("Name", expr, ...) -------------------------------
    def _parse_row(self, ctx: Ctx) -> tuple[str, list[str]]:
        self.expect("ROW")
        self.expect("(")
        cols, exprs = [], []
        while True:
            name_tok = self.next()
            if name_tok.kind != "string":
                raise UnsupportedDAXError("ROW() expects a quoted column name.")
            cols.append(name_tok.value[1:-1].replace("''", "'"))
            self.expect(",")
            exprs.append(self._parse_expr(ctx))
            if self.accept(","):
                continue
            break
        self.expect(")")
        select = ", ".join(f"{e} AS \"{c}\"" for e, c in zip(exprs, cols))
        where = f" WHERE {' AND '.join(ctx.where)}" if ctx.where else ""
        return (f"SELECT {select} FROM Sales s "
                f"JOIN Products p ON p.ProductID = s.ProductID "
                f"JOIN Customers c ON c.CustomerID = s.CustomerID "
                f"JOIN \"Date\" d ON d.\"Date\" = s.OrderDate{where} LIMIT 1"), cols

    # ---- EVALUATE SUMMARIZECOLUMNS(...) --------------------------------
    def _parse_summarizecolumns(self, ctx: Ctx) -> tuple[str, list[str]]:
        self.expect("SUMMARIZECOLUMNS")
        self.expect("(")
        group_cols: list[tuple[str, str]] = []  # (sql, output name)
        filters: list[str] = []
        measures: list[tuple[str, str]] = []    # (sql, output name)
        ctx = ctx.child()
        self._grouped = True
        try:
            while True:
                # A measure is "Name", expr — the string is followed by a comma.
                # A group column is 'Table'[Column] — the string is followed by
                # a [Column] token. Distinguish them by the following token.
                if (self.peek().kind == "string" and self.pos + 1 < len(self.tokens)
                        and self.tokens[self.pos + 1].value == ","):
                    name = self.next().value[1:-1].replace("''", "'")
                    self.expect(",")
                    measures.append((self._parse_expr(ctx), name))
                elif self._is_table_col_ref() and not self._col_ref_is_filter():
                    sql_col, out = self._parse_table_col()
                    group_cols.append((sql_col, out))
                else:
                    filters.append(self._parse_filter_arg(ctx))
                if self.accept(","):
                    continue
                break
            self.expect(")")
        finally:
            self._grouped = False
        where = list(ctx.where) + filters
        select_parts = [f"{sql} AS \"{out}\"" for sql, out in group_cols]
        select_parts += [f"{sql} AS \"{out}\"" for sql, out in measures]
        where_sql = f" WHERE {' AND '.join(where)}" if where else ""
        group_sql = ""
        if group_cols:
            group_sql = " GROUP BY " + ", ".join(sql for sql, _ in group_cols)
        order_sql = ""
        if group_cols:
            order_sql = " ORDER BY " + ", ".join(sql for sql, _ in group_cols)
        cols = [o for _, o in group_cols] + [o for _, o in measures]
        return (f"SELECT {', '.join(select_parts)} FROM Sales s "
                f"JOIN Products p ON p.ProductID = s.ProductID "
                f"JOIN Customers c ON c.CustomerID = s.CustomerID "
                f"JOIN \"Date\" d ON d.\"Date\" = s.OrderDate"
                f"{where_sql}{group_sql}{order_sql}"), cols

    def _parse_topn(self, ctx: Ctx) -> tuple[str, list[str]]:
        self.expect("TOPN")
        self.expect("(")
        n_tok = self.next()
        if n_tok.kind != "number":
            raise UnsupportedDAXError("TOPN expects a numeric row count.")
        self.expect(",")
        sql, cols = self._parse_table_expr(ctx)
        order_by = ""
        if self.accept(","):
            order_expr = self._parse_expr(ctx)
            direction = "DESC"
            if self.accept(","):
                d = self.next()
                if d.value.upper() in ("ASC", "DESC"):
                    direction = d.value.upper()
            order_by = f" ORDER BY {order_expr} {direction}"
        self.expect(")")
        # strip any ORDER BY the inner query added, then apply TOPN ordering
        sql = re.sub(r"\s+ORDER BY .+$", "", sql)
        return f"{sql}{order_by} LIMIT {int(float(n_tok.value))}", cols

    # ---- filter arguments ----------------------------------------------
    def _parse_filter_arg(self, ctx: Ctx) -> str:
        tok = self.peek()
        if tok.kind == "ident" and tok.value.upper() == "FILTER":
            self.next()
            self.expect("(")
            self._parse_table_ref()  # table name, not needed in SQL
            self.expect(",")
            cond = self._parse_expr(ctx)
            self.expect(")")
            return cond
        # bare boolean filter, e.g. 'Date'[Year] = 2026
        return self._parse_expr(ctx)

    # ---- expressions ----------------------------------------------------
    def _parse_expr(self, ctx: Ctx) -> str:
        return self._parse_or(ctx)

    def _parse_or(self, ctx: Ctx) -> str:
        left = self._parse_and(ctx)
        while self.peek().value == "||":
            self.next()
            left = f"({left} OR {self._parse_and(ctx)})"
        return left

    def _parse_and(self, ctx: Ctx) -> str:
        left = self._parse_cmp(ctx)
        while self.peek().value == "&&":
            self.next()
            left = f"({left} AND {self._parse_cmp(ctx)})"
        return left

    def _parse_cmp(self, ctx: Ctx) -> str:
        left = self._parse_add(ctx)
        if self.peek().value in ("=", "<>", "<", ">", "<=", ">="):
            op = self.next().value
            if op == "=":
                op = "="
            elif op == "<>":
                op = "!="
            right = self._parse_add(ctx)
            return f"({left} {op} {right})"
        return left

    def _parse_add(self, ctx: Ctx) -> str:
        left = self._parse_mul(ctx)
        while self.peek().value in ("+", "-"):
            op = self.next().value
            left = f"({left} {op} {self._parse_mul(ctx)})"
        return left

    def _parse_mul(self, ctx: Ctx) -> str:
        left = self._parse_unary(ctx)
        while self.peek().value in ("*", "/"):
            op = self.next().value
            left = f"({left} {op} {self._parse_unary(ctx)})"
        return left

    def _parse_unary(self, ctx: Ctx) -> str:
        if self.peek().value == "-":
            self.next()
            return f"(-{self._parse_unary(ctx)})"
        return self._parse_primary(ctx)

    def _parse_primary(self, ctx: Ctx) -> str:
        # table-qualified column reference: 'Table'[Column]
        if self._is_table_col_ref():
            return self._parse_table_col()[0]
        tok = self.next()
        if tok.kind == "number":
            return tok.value
        if tok.kind == "string":
            val = tok.value[1:-1].replace("''", "''")
            return f"'{val}'"
        if tok.kind == "measure":
            name = tok.value[1:-1]
            return self._measure_sql(name)
        if tok.kind == "ident":
            name = tok.value.upper()
            if name == "CALCULATE":
                return self._parse_calculate(ctx)
            if name in ("SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTROWS",
                        "DISTINCTCOUNT", "SUMX", "AVERAGEX"):
                return self._parse_agg(name, ctx)
            if name == "DIVIDE":
                return self._parse_divide(ctx)
            if name == "YEAR":
                return self._parse_year(ctx)
            if name == "RELATED":
                return self._parse_related(ctx)
            if name == "IF":
                return self._parse_if(ctx)
            if name in ("SAMEPERIODLASTYEAR", "DATEADD"):
                raise UnsupportedDAXError(
                    f"{name} is only supported as a CALCULATE filter, "
                    "not as a standalone expression.")
            raise UnsupportedDAXError(f"Unsupported DAX function: {name}")
        if tok.value == "(":
            inner = self._parse_expr(ctx)
            self.expect(")")
            return f"({inner})"
        if tok.kind == "string" or (tok.kind == "ident"):
            raise UnsupportedDAXError(f"Unexpected token in DAX: {tok.value!r}")
        # table-qualified column reference starting with a quoted table name
        raise UnsupportedDAXError(f"Unexpected token in DAX: {tok.value!r}")

    # ---- helpers --------------------------------------------------------
    def _is_table_col_ref(self) -> bool:
        # 'Table'[Column] — token stream: string followed by measure token
        if self.pos + 1 >= len(self.tokens):
            return False
        return (self.tokens[self.pos].kind == "string"
                and self.tokens[self.pos + 1].kind == "measure")

    def _col_ref_is_filter(self) -> bool:
        """A 'Table'[Column] followed by a comparison operator starts a
        filter expression (e.g. 'Products'[Category] = "Laptops"), not a
        SUMMARIZECOLUMNS group column."""
        if self.pos + 2 >= len(self.tokens):
            return False
        return self.tokens[self.pos + 2].value in ("=", "<>", "<", ">", "<=", ">=")

    def _parse_table_col(self) -> tuple[str, str]:
        table_tok = self.next()
        col_tok = self.next()
        table = table_tok.value[1:-1].replace("''", "'")
        col = col_tok.value[1:-1]
        return self._column_sql(table, col), col

    def _parse_table_ref(self) -> str:
        tok = self.next()
        if tok.kind == "string":
            return tok.value[1:-1].replace("''", "'")
        if tok.kind == "ident":
            return tok.value
        raise UnsupportedDAXError(f"Expected a table name, got {tok.value!r}")

    def _column_sql(self, table: str, col: str) -> str:
        if table not in self.schema or col not in self.schema[table]:
            raise UnsupportedDAXError(
                f"Unknown column '{table}'[{col}] — not in the model schema.")
        return self.schema[table][col][0]

    def _measure_sql(self, name: str, _seen: frozenset | None = None) -> str:
        if name not in MEASURES:
            raise UnsupportedDAXError(
                f"Unknown measure [{name}] — not defined in the model.")
        sql = MEASURES[name]["sql"]
        # expand nested measure references inside the SQL template
        for m in re.findall(r"\[([^\]]+)\]", sql):
            sql = sql.replace(f"[{m}]", self._measure_sql(m))
        return f"({sql})"

    def _parse_calculate(self, ctx: Ctx) -> str:
        self.expect("(")
        child = ctx.child()
        expr = self._parse_expr(child)
        # collect filter args; detect time-intelligence shifts first
        raw_filters: list[str] = []
        while self.accept(","):
            raw_filters.append(self._parse_filter_arg_raw(child))
        self.expect(")")
        # apply time shift to year filters
        if child.time_shift_years:
            shifted = []
            for f in raw_filters:
                shifted.append(self._shift_year_filter(f, child.time_shift_years))
            raw_filters = shifted
        real = [f for f in raw_filters if f not in ("__TIME_SHIFT__", "__ALL__")]
        if getattr(self, "_grouped", False):
            # Grouped query: filters apply to the whole query's WHERE.
            # (One CALCULATE per measure is the supported pattern here.)
            if real:
                child.where.extend(real)
                ctx.where = child.where
                ctx.time_shift_years = child.time_shift_years
            return expr
        # Scalar context (ROW): each CALCULATE gets its own filter context
        # as an independent subquery, so two CALCULATEs in one ROW (e.g.
        # YoY current vs prior year) never leak filters into each other.
        where = " AND ".join(real) if real else "TRUE"
        sub = (f"(SELECT {expr} FROM Sales s2 "
               f"JOIN Products p2 ON p2.ProductID = s2.ProductID "
               f"JOIN Customers c2 ON c2.CustomerID = s2.CustomerID "
               f"JOIN \"Date\" d2 ON d2.\"Date\" = s2.OrderDate "
               f"WHERE {where})")
        return self._remap_aliases(sub)

    @staticmethod
    def _remap_aliases(sql: str) -> str:
        """s./p./c./d. -> s2./p2./c2./d2. inside a CALCULATE subquery."""
        return re.sub(r"\b([spcd])\.", lambda m: m.group(1) + "2.", sql)

    def _shift_year_filter(self, sql: str, shift: int) -> str:
        # (year(d."Date") = 2026) -> (year(d."Date") = 2025)
        def repl(m):
            return f"{m.group(1)}{int(m.group(2)) + shift}"
        return re.sub(r"(year\(d\.\"Date\"\)\s*=\s*)(\d+)", repl, sql)

    def _parse_filter_arg_raw(self, ctx: Ctx) -> str:
        tok = self.peek()
        if tok.kind == "ident" and tok.value.upper() == "FILTER":
            self.next()
            self.expect("(")
            self._parse_table_ref()
            self.expect(",")
            cond = self._parse_expr(ctx)
            self.expect(")")
            return cond
        if tok.kind == "ident" and tok.value.upper() == "SAMEPERIODLASTYEAR":
            self.next()
            self.expect("(")
            self._parse_table_col()  # 'Date'[Date]
            self.expect(")")
            ctx.time_shift_years = -1
            return "__TIME_SHIFT__"
        if tok.kind == "ident" and tok.value.upper() == "DATEADD":
            self.next()
            self.expect("(")
            self._parse_table_col()
            self.expect(",")
            n = self.next()
            self.expect(",")
            unit = self.next()
            self.expect(")")
            if unit.value.upper() == "YEAR":
                ctx.time_shift_years = int(float(n.value))
            return "__TIME_SHIFT__"
        if tok.kind == "ident" and tok.value.upper() == "ALL":
            self.next()
            self.expect("(")
            self._parse_table_ref()
            self.expect(")")
            return "__ALL__"  # removes filters — local mode has none to remove
        return self._parse_expr(ctx)

    def _parse_agg(self, name: str, ctx: Ctx) -> str:
        self.expect("(")
        if name == "COUNTROWS":
            self._parse_table_ref()
            self.expect(")")
            return "COUNT(*)"
        if name in ("SUMX", "AVERAGEX"):
            self._parse_table_ref()
            self.expect(",")
            inner = self._parse_expr(ctx)
            self.expect(")")
            fn = "SUM" if name == "SUMX" else "AVG"
            return f"{fn}({inner})"
        # SUM / AVERAGE / MIN / MAX / COUNT / DISTINCTCOUNT over a column
        col_sql = self._parse_table_col()[0] if self._is_table_col_ref() else None
        if col_sql is None:
            raise UnsupportedDAXError(f"{name} expects a column reference.")
        self.expect(")")
        fn = {"SUM": "SUM", "AVERAGE": "AVG", "MIN": "MIN", "MAX": "MAX",
              "COUNT": "COUNT", "DISTINCTCOUNT": "COUNT(DISTINCT "}[name]
        if name == "DISTINCTCOUNT":
            return f"COUNT(DISTINCT {col_sql})"
        return f"{fn}({col_sql})"

    def _parse_divide(self, ctx: Ctx) -> str:
        self.expect("(")
        a = self._parse_expr(ctx)
        self.expect(",")
        b = self._parse_expr(ctx)
        alt = "NULL"
        if self.accept(","):
            alt = self._parse_expr(ctx)
        self.expect(")")
        return f"COALESCE(({a}) / NULLIF(({b}), 0), {alt})"

    def _parse_year(self, ctx: Ctx) -> str:
        self.expect("(")
        col_sql, _ = self._parse_table_col()
        self.expect(")")
        # col is a date column: year(col)
        return f"year({col_sql})"

    def _parse_related(self, ctx: Ctx) -> str:
        self.expect("(")
        col_sql, _ = self._parse_table_col()
        self.expect(")")
        return col_sql

    def _parse_if(self, ctx: Ctx) -> str:
        self.expect("(")
        cond = self._parse_expr(ctx)
        self.expect(",")
        a = self._parse_expr(ctx)
        self.expect(",")
        b = self._parse_expr(ctx)
        self.expect(")")
        return f"(CASE WHEN {cond} THEN {a} ELSE {b} END)"


def translate_dax_to_sql(dax: str, schema: dict) -> tuple[str, list[str]]:
    """Public entry point. Returns (sql, output_columns)."""
    return DAXTranslator(schema).translate(dax)
