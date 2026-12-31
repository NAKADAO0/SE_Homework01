"""Run with streamlit run web_app.py. Helpers remain importable without a UI."""

from code_analyzer.workbench.intent import (
    extract_best_refactored_code, extract_pasted_code, parse_user_intent_and_prompt,
)

__all__ = ["extract_best_refactored_code", "extract_pasted_code", "parse_user_intent_and_prompt"]


if __name__ == "__main__":
    from code_analyzer.workbench.view import main
    main()
