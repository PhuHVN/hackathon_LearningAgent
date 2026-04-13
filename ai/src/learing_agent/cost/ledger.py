from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


@dataclass(frozen=True)
class CostEvent:
    id: str
    ts: str
    request_id: str
    session_id: str | None
    user_id: str | None
    task_type: str
    component: str
    units: float
    unit_usd: float
    amount_usd: float
    meta: dict[str, Any]


class CostLedger:
    """Ghi nhận chi phí theo component, request, session, task — phục vụ dashboard & cảnh báo."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self._db_path)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _init_schema(self) -> None:
        with self._conn() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS cost_events (
                    id TEXT PRIMARY KEY,
                    ts TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    session_id TEXT,
                    user_id TEXT,
                    task_type TEXT NOT NULL,
                    component TEXT NOT NULL,
                    units REAL NOT NULL,
                    unit_usd REAL NOT NULL,
                    amount_usd REAL NOT NULL,
                    meta_json TEXT
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_cost_ts ON cost_events(ts)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_cost_request ON cost_events(request_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_cost_session ON cost_events(session_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_cost_user ON cost_events(user_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_cost_task ON cost_events(task_type)")

    def log(
        self,
        *,
        request_id: str,
        task_type: str,
        component: str,
        units: float,
        unit_usd: float,
        session_id: str | None = None,
        user_id: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> str:
        eid = str(uuid.uuid4())
        ts = datetime.now(timezone.utc).isoformat()
        amount = float(units) * float(unit_usd)
        meta_json = json.dumps(meta or {}, ensure_ascii=False)
        with self._conn() as con:
            con.execute(
                """
                INSERT INTO cost_events
                (id, ts, request_id, session_id, user_id, task_type, component, units, unit_usd, amount_usd, meta_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, ts, request_id, session_id, user_id, task_type, component, units, unit_usd, amount, meta_json),
            )
        return eid

    def daily_total_usd(self, day: str | None = None) -> float:
        """day: YYYY-MM-DD in UTC; default today."""
        if day is None:
            day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        prefix = f"{day}%"
        with self._conn() as con:
            row = con.execute(
                "SELECT COALESCE(SUM(amount_usd), 0) AS s FROM cost_events WHERE ts LIKE ?",
                (prefix,),
            ).fetchone()
        return float(row["s"])

    def top_components(self, limit: int = 8) -> list[dict[str, Any]]:
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT component, SUM(amount_usd) AS total, SUM(units) AS units
                FROM cost_events
                GROUP BY component
                ORDER BY total DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [{"component": r["component"], "total_usd": float(r["total"]), "units": float(r["units"])} for r in rows]

    def request_total_usd(self, request_id: str) -> float:
        with self._conn() as con:
            row = con.execute(
                """
                SELECT COALESCE(SUM(amount_usd), 0) AS s
                FROM cost_events
                WHERE request_id = ? AND component != 'answer_total_marker'
                """,
                (request_id,),
            ).fetchone()
        return float(row["s"])

    def summary(
        self,
        *,
        group_by: str,
        since_iso: str | None = None,
    ) -> list[dict[str, Any]]:
        allowed = {"day", "month", "user_id", "request_id", "session_id", "task_type", "query"}
        if group_by not in allowed:
            raise ValueError(f"group_by must be one of {sorted(allowed)}")
        if group_by == "day":
            expr = "substr(ts, 1, 10)"
        elif group_by == "month":
            expr = "substr(ts, 1, 7)"
        elif group_by == "query":
            expr = "json_extract(COALESCE(meta_json, '{}'), '$.query_fingerprint')"
        else:
            expr = group_by
        where = ""
        params: list[Any] = []
        if since_iso:
            where = "WHERE ts >= ?"
            params.append(since_iso)
        sql = f"""
            SELECT {expr} AS bucket, SUM(amount_usd) AS total_usd, COUNT(*) AS events
            FROM cost_events
            {where}
            GROUP BY bucket
            ORDER BY total_usd DESC
        """
        with self._conn() as con:
            rows = con.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append({"bucket": r["bucket"], "total_usd": float(r["total_usd"]), "events": int(r["events"])})
        return out

    def _sum_units_day_component(self, day: str, component: str) -> float:
        prefix = f"{day}%"
        with self._conn() as con:
            row = con.execute(
                """
                SELECT COALESCE(SUM(units), 0) AS s
                FROM cost_events
                WHERE ts LIKE ? AND component = ?
                """,
                (prefix, component),
            ).fetchone()
        return float(row["s"])

    def token_totals_for_day(self, day: str | None = None) -> dict[str, int]:
        """day: YYYY-MM-DD UTC. Ưu tiên token_prompt/token_completion; nếu chưa có (dữ liệu cũ) dùng llm_*_est."""
        if day is None:
            day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        p = int(self._sum_units_day_component(day, "token_prompt"))
        c = int(self._sum_units_day_component(day, "token_completion"))
        if p == 0 and c == 0:
            p = int(self._sum_units_day_component(day, "llm_input_tokens_est"))
            c = int(self._sum_units_day_component(day, "llm_output_tokens_est"))
        return {"prompt": p, "completion": c, "total": p + c}

    def token_usage_by_day(self, *, days: int = 14) -> list[dict[str, Any]]:
        """Lịch sử token theo ngày UTC (prompt / completion / total)."""
        days = max(1, min(int(days), 366))
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT
                  substr(ts, 1, 10) AS day,
                  COALESCE(SUM(CASE WHEN component = 'token_prompt' THEN units ELSE 0 END), 0) AS prompt,
                  COALESCE(SUM(CASE WHEN component = 'token_completion' THEN units ELSE 0 END), 0) AS completion
                FROM cost_events
                WHERE substr(ts, 1, 10) >= ?
                GROUP BY substr(ts, 1, 10)
                ORDER BY day DESC
                """,
                (cutoff,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            day = str(r["day"])
            p = int(float(r["prompt"]))
            c = int(float(r["completion"]))
            if p == 0 and c == 0:
                p = int(self._sum_units_day_component(day, "llm_input_tokens_est"))
                c = int(self._sum_units_day_component(day, "llm_output_tokens_est"))
            out.append({"day": day, "prompt": p, "completion": c, "total": p + c})
        return out

    def token_by_provider_today(self) -> dict[str, dict[str, int]]:
        """Phân bổ token hôm nay theo provider (từ meta_json llm_provider)."""
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        prefix = f"{day}%"
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT meta_json, component, units
                FROM cost_events
                WHERE ts LIKE ? AND component IN ('token_prompt', 'token_completion')
                """,
                (prefix,),
            ).fetchall()
        out: dict[str, dict[str, int]] = {}
        for r in rows:
            try:
                meta = json.loads(r["meta_json"] or "{}")
            except json.JSONDecodeError:
                meta = {}
            prov = str(meta.get("llm_provider") or "unknown")
            if prov not in out:
                out[prov] = {"prompt": 0, "completion": 0, "total": 0}
            u = int(float(r["units"]))
            if r["component"] == "token_prompt":
                out[prov]["prompt"] += u
            else:
                out[prov]["completion"] += u
        for v in out.values():
            v["total"] = v["prompt"] + v["completion"]
        if not out:
            with self._conn() as con:
                rows_fb = con.execute(
                    """
                    SELECT meta_json, component, units
                    FROM cost_events
                    WHERE ts LIKE ? AND component IN ('llm_input_tokens_est', 'llm_output_tokens_est')
                    """,
                    (prefix,),
                ).fetchall()
            for r in rows_fb:
                try:
                    meta = json.loads(r["meta_json"] or "{}")
                except json.JSONDecodeError:
                    meta = {}
                prov = str(meta.get("llm_provider") or "unknown")
                if prov not in out:
                    out[prov] = {"prompt": 0, "completion": 0, "total": 0}
                u = int(float(r["units"]))
                if r["component"] == "llm_input_tokens_est":
                    out[prov]["prompt"] += u
                else:
                    out[prov]["completion"] += u
            for v in out.values():
                v["total"] = v["prompt"] + v["completion"]
        return out
