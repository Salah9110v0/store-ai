"""Thin backward-compatible facade over the modular `backend.ai` package."""

import os
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.data_connector import UniversalDataConnector
from backend.ai.llm_runtime import LLMRuntime
from backend.ai.intent_analyzer import IntentAnalyzer, normalize_arabic
from backend.ai.schema_profiler import SchemaProfiler, format_limit_query, get_sql_dialect
from backend.ai.sql_builder import SQLBuilder
from backend.ai.chart_advisor import ChartAdvisor
from backend.ai.report_formatter import ReportFormatter


class StoreAIEngine:
    """
    Facade preserving the complete public and test API of StoreAIEngine while
    delegating cleanly to single-responsibility modules under `backend/ai/`.
    """

    def __init__(
        self,
        db: Optional[UniversalDataConnector] = None,
        ollama_url: str = "http://localhost:11434",
        model_name: str = "qwen2.5:3b",
    ):
        self.db = db or UniversalDataConnector()
        self.conversation_history: List[Dict[str, Any]] = []

        self.runtime = LLMRuntime(ollama_url=ollama_url, model_name=model_name)
        self.intent_analyzer = IntentAnalyzer()
        self.sql_builder = SQLBuilder(
            db=self.db,
            intent_analyzer=self.intent_analyzer,
            get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            history_fn=lambda: self.conversation_history,
        )
        self.profiler = SchemaProfiler(
            db=self.db,
            get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            sanitize_fn=lambda sql, d=None: self._sanitize_sql_for_execution(sql, dialect=d),
        )
        self.chart_advisor = ChartAdvisor(
            db=self.db,
            get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            sanitize_fn=lambda sql, d=None: self._sanitize_sql_for_execution(sql, dialect=d),
            retry_sql_fn=lambda p, sql, err: self.retry_sql_with_llm(p, sql, err),
        )
        self.formatter = ReportFormatter(
            get_llama_fn=lambda: self._get_llama(),
            chat_fn=lambda llama, **kw: self._safe_chat_completion(llama, **kw),
            ollama_check_fn=lambda: self.is_ollama_available(),
            history_fn=lambda: self.conversation_history,
            currency_fn=lambda: self.detect_currency_symbol(),
            ollama_url=ollama_url,
            model_name=model_name,
        )

    @property
    def last_entity(self) -> Dict[str, Optional[str]]:
        return self.intent_analyzer.last_entity

    @property
    def model_path(self) -> Optional[str]:
        return self.runtime.model_path

    @model_path.setter
    def model_path(self, val: Optional[str]):
        self.runtime.model_path = val

    @property
    def models_dir(self) -> str:
        return self.runtime.models_dir

    def reload_config(self):
        self.runtime.reload_config()

    def _find_gguf_model(self) -> Optional[str]:
        return self.runtime.find_gguf_model()

    def _get_llama(self):
        return self.runtime.get_llama()

    def _safe_chat_completion(self, llama, **kwargs):
        return self.runtime.safe_chat_completion(llama, **kwargs)

    def is_ollama_available(self) -> bool:
        return self.runtime.is_ollama_available()

    def get_ai_status(self) -> Tuple[str, str]:
        return self.runtime.get_ai_status()

    def _clean_ai_output(self, raw_text: str) -> Tuple[str, List[str]]:
        return LLMRuntime.clean_ai_output(raw_text)

    def is_standard_schema(self) -> bool:
        return self.sql_builder.is_standard_schema()

    def _sanitize_sql_for_execution(self, sql: str, dialect: Optional[str] = None) -> str:
        return self.sql_builder.sanitize_sql_for_execution(sql, dialect=dialect)

    def generate_sql_with_llm(self, prompt: str) -> Optional[str]:
        return self.sql_builder.generate_sql_with_llm(prompt)

    def retry_sql_with_llm(self, prompt: str, failed_sql: str, error_msg: str) -> Optional[str]:
        return self.sql_builder.retry_sql_with_llm(prompt, failed_sql, error_msg)

    def detect_currency_symbol(self, tables: Optional[List[Dict[str, Any]]] = None) -> str:
        return self.profiler.detect_currency_symbol(tables=tables)

    def profile_database(self, force_refresh: bool = False) -> Dict[str, Any]:
        return self.profiler.profile_database(force_refresh=force_refresh)

    def extract_and_update_entities(self, prompt: str):
        self.intent_analyzer.extract_and_update_entities(prompt)

    def resolve_context_prompt(self, user_prompt: str) -> str:
        return self.intent_analyzer.resolve_context_prompt(user_prompt)

    def analyze_arabic_intent(self, prompt: str) -> Dict[str, Any]:
        return self.intent_analyzer.analyze_arabic_intent(prompt)

    def generate_smart_sql(self, prompt: str) -> Tuple[str, str]:
        return self.sql_builder.generate_smart_sql(prompt)

    def rule_based_query_router(self, user_prompt: str) -> Tuple[str, str]:
        return self.sql_builder.rule_based_query_router(user_prompt)

    def generate_ai_deep_analysis(
        self,
        prompt: str,
        scenario: str,
        summary_stats: Dict[str, Any],
        sample_items: List[Dict[str, Any]],
        currency_symbol: Optional[str] = None,
    ) -> Tuple[str, List[str]]:
        return self.formatter.generate_ai_deep_analysis(
            prompt, scenario, summary_stats, sample_items, currency_symbol=currency_symbol
        )

    def process_manager_request(self, user_prompt: str) -> Dict[str, Any]:
        """Process Arabic manager query through intent, SQL execution, and executive formatting."""
        self.extract_and_update_entities(user_prompt)
        resolved_prompt = self.resolve_context_prompt(user_prompt)
        intent = self.analyze_arabic_intent(resolved_prompt)

        detected_scenario = "custom_dynamic"
        scenario_checks = [
            ("is_top_selling", "top_selling"),
            ("is_low_stock", "low_stock"),
            ("is_branch_sales", "branch_sales"),
            ("is_profit", "profit_analysis"),
            ("is_payment", "payment_analysis"),
            ("is_category_sales", "category_sales"),
            ("is_price_high", "price_extremes"),
            ("is_price_low", "price_extremes"),
        ]
        for flag, name in scenario_checks:
            if intent.get(flag):
                detected_scenario = name
                break

        sql_query, scenario, columns, rows = "", "general", [], []
        if self.is_standard_schema():
            sql_query, scenario = self.rule_based_query_router(resolved_prompt)
            columns, rows, error = self.db.execute_query(sql_query)
            if error or not rows:
                sql_query, scenario = self.rule_based_query_router("تقرير جرد شامل")
                columns, rows, _ = self.db.execute_query(sql_query)
        else:
            llm_sql = self.generate_sql_with_llm(resolved_prompt)
            if llm_sql:
                q_cols, q_rows, q_err = self.db.execute_query(llm_sql)
                if q_err or SQLBuilder.is_empty_or_zero_where_result(q_rows, llm_sql):
                    retry_feedback = q_err or (
                        "Query executed with 0 rows / COUNT=0 because the WHERE filter literal did not match "
                        "the exact stored string. Use EXACT Distinct Values from schema or LIKE '%keyword%'."
                    )
                    retry_sql = self.retry_sql_with_llm(resolved_prompt, llm_sql, retry_feedback)
                    if retry_sql:
                        r_cols, r_rows, r_err = self.db.execute_query(retry_sql)
                        if not r_err and r_rows and (
                            not SQLBuilder.is_empty_or_zero_where_result(r_rows, retry_sql) or q_err
                        ):
                            llm_sql, q_cols, q_rows, q_err = retry_sql, r_cols, r_rows, r_err
                if not q_err and q_rows:
                    sql_query, columns, rows, scenario = llm_sql, q_cols, q_rows, detected_scenario

            if not rows:
                sql_query, scenario = self.generate_smart_sql(resolved_prompt)
                columns, rows, _ = self.db.execute_query(sql_query)
                if not rows:
                    tbls = self.db.get_table_names()
                    primary_tbl = tbls[0] if tbls else "data"
                    q_ptbl = self.db._quote_identifier(primary_tbl) if hasattr(self.db, "_quote_identifier") else f"[{primary_tbl}]"
                    fallback_sql = format_limit_query(f"SELECT * FROM {q_ptbl}", 25, get_sql_dialect(self.db))
                    f_cols, f_rows, _ = self.db.execute_query(fallback_sql)
                    if f_rows:
                        sql_query, columns, rows, scenario = fallback_sql, f_cols, f_rows, detected_scenario

        report_payload = self.formatter.format_report(
            user_prompt=user_prompt,
            scenario=scenario,
            sql_query=sql_query,
            columns=columns,
            rows=rows,
            last_entity=self.last_entity,
        )
        self.conversation_history.append({
            "user": user_prompt,
            "title": report_payload["title"],
            "scenario": scenario,
            "sql": sql_query,
        })
        return report_payload

    def generate_custom_chart(self, prompt: str) -> Dict[str, Any]:
        return self.chart_advisor.generate_custom_chart(prompt)

    def get_dynamic_chart_suggestions(self) -> List[str]:
        return self.chart_advisor.get_dynamic_chart_suggestions()
