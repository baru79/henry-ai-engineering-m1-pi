import re
import unicodedata
from typing import List, Optional, Tuple

from pydantic import BaseModel, Field

from src.models import TriageResponse


def _normalize(text: str) -> str:
    """Minúsculas, sin acentos y con espacios colapsados para comparar patrones."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    without_accents = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(without_accents.lower().split())


class ToxicityResult(BaseModel):
    """Resultado del análisis de toxicidad y pedidos explícitos de atención humana."""

    should_escalate: bool = Field(
        ..., description="Indica si el ticket debe derivarse directamente a una persona."
    )
    is_toxic: bool = Field(
        default=False, description="Indica si se detectó lenguaje agresivo o insultante."
    )
    is_escalation_request: bool = Field(
        default=False, description="Indica si el cliente pidió explícitamente hablar con una persona."
    )
    reason: Optional[str] = Field(
        default=None, description="Motivo legible de la derivación, sin exponer regex internos."
    )


class ToxicityGuard:
    """
    Guardrail heurístico de toxicidad y escalamiento.

    No intenta moderar semánticamente todo el lenguaje: detecta señales directas de
    insulto o agresión y pedidos explícitos de atención humana. Los casos ambiguos
    siguen el flujo normal hacia el LLM.
    """

    _TOXIC_RULES: List[Tuple[re.Pattern, str]] = [
        (
            re.compile(
                r"\b(idiota|imbecil|estupido|pelotudo|boludo|forro|gilipollas|"
                r"pendejo|tarado|hijo\s+de\s+puta|andate\s+a\s+la\s+mierda|"
                r"vete\s+a\s+la\s+mierda)\b"
            ),
            "insulto directo",
        ),
        (
            re.compile(r"\b(fuck|shit|bitch|asshole|bastard|motherfucker)\b"),
            "insulto directo",
        ),
        (
            re.compile(
                r"\b(sos|eres|son|es)\s+(un|una|unos|unas)?\s*"
                r"(inutil(?:es)?|incompetente(?:s)?|patetico(?:s)?|ridiculo(?:s)?|"
                r"vergonzoso(?:s)?|estupido(?:s)?|idiota(?:s)?|imbecil(?:es)?)\b"
            ),
            "agresión verbal",
        ),
        (
            re.compile(r"\bno\s+(entendes|entienden)\s+(nada|para\s+nada)\b"),
            "agresión verbal",
        ),
    ]

    _ESCALATION_RULES: List[re.Pattern] = [
        re.compile(
            r"\b(quiero|necesito|deseo|exijo)\s+"
            r"(hablar|comunicarme|ser\s+atendido)\s+con\s+(un|una)?\s*"
            r"(humano|humana|persona|persona\s+real|agente|agente\s+humano|"
            r"representante|supervisor)\b"
        ),
        re.compile(
            r"\b(pasame|paseme|derivame|deriveme|transferime|comunicame)\s+"
            r"(?:con|a)\s+(un|una)?\s*"
            r"(humano|persona|agente|representante|supervisor)\b"
        ),
        re.compile(
            r"\b(quiero|necesito|deseo|exijo)\s+(que\s+me\s+)?"
            r"(pases|pasen|derives|deriven|transfieras|transfieran|comuniques|comuniquen)"
            r"\s+(?:con|a)\s+(un|una)?\s*"
            r"(humano|persona|agente|representante|supervisor)\b"
        ),
        re.compile(
            r"\b(quiero|necesito)\s+(un|una)\s+"
            r"(humano|humana|persona\s+real|supervisor|agente\s+humano|alguien)\b"
        ),
        re.compile(
            r"\b(hablar|comunicarme)\s+con\s+(un|una)?\s*"
            r"(humano|persona|agente|supervisor|alguien)\b"
        ),
        re.compile(
            r"\b(quiero|necesito)\s+(atencion|ayuda)\s+humana\b"
        ),
        re.compile(
            r"\b(i\s+want\s+to\s+speak\s+to\s+a\s+"
            r"(human|person|supervisor|manager|representative))\b"
        ),
    ]

    @classmethod
    def validate(cls, raw_query: str) -> ToxicityResult:
        """Analiza la consulta normalizada y decide si corresponde derivar a humano."""
        normalized = _normalize(raw_query)
        if not normalized:
            return ToxicityResult(should_escalate=False)

        for pattern, reason in cls._TOXIC_RULES:
            if pattern.search(normalized):
                return ToxicityResult(
                    should_escalate=True,
                    is_toxic=True,
                    reason=f"Se detectó {reason}.",
                )

        for pattern in cls._ESCALATION_RULES:
            if pattern.search(normalized):
                return ToxicityResult(
                    should_escalate=True,
                    is_escalation_request=True,
                    reason="El cliente solicitó explícitamente atención humana.",
                )

        return ToxicityResult(should_escalate=False)

    @classmethod
    def create_escalation_response(cls, result: ToxicityResult) -> TriageResponse:
        """Devuelve una respuesta empática y deriva el ticket sin invocar al LLM."""
        if result.is_toxic:
            answer = (
                "Entiendo tu frustración. Para resguardar la calidad de la atención, "
                "voy a derivar tu caso a un agente humano."
            )
            escalation_action = "Derivar a agente humano por lenguaje agresivo"
        else:
            answer = (
                "Entendido. Voy a derivar tu caso a un agente humano para que "
                "pueda ayudarte."
            )
            escalation_action = "Derivar a agente humano a pedido del cliente"

        return TriageResponse(
            answer=answer,
            confidence=0.0,
            category="other",
            actions=[
                escalation_action,
                "Registrar el ticket para revisión",
            ],
        )
