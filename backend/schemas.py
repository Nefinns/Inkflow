from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Mode = Literal["analisis", "controlada", "creativa"]
Category = Literal["ortografia", "gramatica", "puntuacion", "tipografia", "estilo",
                   "continuidad", "narrativa", "publicacion", "factual"]
Change = Literal["lenguaje", "continuidad", "dialogo", "ritmo", "descripcion", "estructura", "trama", "contenido"]
Short = Annotated[str, Field(min_length=1, max_length=200)]
Explanation = Annotated[str, Field(min_length=1, max_length=2000)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class ProjectIn(Schema):
    title: Short
    author: Short
    genre: Literal["realista", "historica", "ciencia ficcion", "fantasia", "otro"]
    description: str = Field(default="", max_length=3000)


class ProjectMetadataIn(Schema):
    author: Short
    description: str = Field(max_length=3000)
    expected_author: Short
    expected_description: str = Field(max_length=3000)


CatalogField = Literal["title", "author", "description"]


class Paragraph(Schema):
    id: str
    text: str
    heading: int = 0
    page: int | None = None


class AnalysisIn(Schema):
    source_version_id: str
    model: str | None = Field(default=None, min_length=1, max_length=128)
    mode: Mode = "analisis"
    verify_real_world: bool = False
    allow_creative_prefix: bool = False
    auto_rewrite: bool = False
    creative_level: Literal["ligera", "moderada", "profunda"] = "ligera"
    allowed_changes: list[Change] = Field(default_factory=list, max_length=8)
    author_instructions: str = Field(default="", max_length=3000)


class Decision(Schema):
    proposal_id: str
    action: Literal["aprobar", "rechazar", "editar", "catalogo", "revisada"]
    catalog_field: CatalogField | None = None
    replacement: str | None = Field(default=None, max_length=3000)
    position: int | None = Field(default=None, ge=0)
    anchor: str | None = Field(default=None, max_length=5000)


class ManualProposalIn(Schema):
    approval_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    paragraph_id: Short
    original: str = Field(min_length=1, max_length=5000)
    replacement: str = Field(max_length=3000)
    position: int | None = Field(default=None, ge=0)


class ApprovalIn(Schema):
    phase: Literal["decisiones", "final"]
    approve: bool
    approval_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    decisions: list[Decision] = Field(default_factory=list, max_length=200)
    canon_ids: list[str] = Field(default_factory=list, max_length=100)
    creative_diff_ids: list[str] | None = Field(default=None, max_length=240)


class CanonApprovalIn(Schema):
    candidates_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    canon_ids: list[str] = Field(min_length=1, max_length=100)


class RewriteIn(Schema):
    approve: bool
    approval_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class Plan(Schema):
    summary: Explanation
    priorities: list[Short] = Field(max_length=10)


class Observation(Schema):
    category: Category
    catalog_field: CatalogField | None
    paragraph_id: str | None
    description: Explanation
    explanation: Explanation
    severity: Literal["baja", "media", "alta"]
    original: str | None
    replacement: str | None
    start: int | None
    evidence_ids: list[Short] = Field(max_length=10)


class CanonFact(Schema):
    name: Short
    kind: Literal["personaje", "lugar", "objeto", "acontecimiento", "organizacion"]
    attribute: Short
    value: Short
    paragraph_id: Short


class EditorialResult(Schema):
    summary: Explanation
    observations: list[Observation] = Field(max_length=45)
    canon: list[CanonFact] = Field(max_length=45)


class Verdict(Schema):
    approved: bool
    feedback: Explanation
    roles_to_repair: list[Literal["coordinador", "editor", "narrativo", "editorial"]] = Field(max_length=4)


class CreativeText(Schema):
    text: Annotated[str, Field(min_length=1, max_length=45000)]


class Justification(Schema):
    diff_id: Short
    category: Change
    reason: Explanation
    impact: Explanation


class CreativeReport(Schema):
    summary: Explanation
    justifications: list[Justification] = Field(max_length=240)
