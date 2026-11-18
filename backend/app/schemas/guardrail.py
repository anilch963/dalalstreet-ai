from pydantic import BaseModel


class GuardrailResult(BaseModel):
    passed: bool
    final: bool = False  # True once the report is released (passed or retries exhausted)
    revision: int = 0
    numbers_checked: int
    numbers_verified: int
    unverified: list[str]
    advice_phrases: list[str]
    citation_coverage: float  # share of report sections backed by >= 1 citation
    uncited_sections: list[str]
    disclaimer_present: bool
    corrections: list[str]

    @property
    def numeric_accuracy(self) -> float:
        return 1.0 if not self.numbers_checked else self.numbers_verified / self.numbers_checked
