from typing import Literal, Optional
from pydantic import BaseModel, Field


class RawLeader(BaseModel):
    name: str = Field(description="Full name of founder, executive, or team member.")
    role: str = Field(description="Role or job title, e.g., Co-Founder & CEO.")
    linkedin_url: Optional[str] = Field(
        default=None,
        description="Exact linkedin.com/in/ URL if explicitly present in the provided text; else null.",
    )
    source_url: Optional[str] = Field(
        default=None,
        description="URL where this person was mentioned.",
    )


class LLMEnrichment(BaseModel):
    company_name: str = Field(description="Official brand/company name.")
    company_overview: str = Field(
        description="Concise 2-sentence summary of what the company builds and does."
    )
    target_audience_icp: str = Field(
        description="Ideal customer profile / who the product is built for."
    )
    contact_emails: list[str] = Field(
        default_factory=list,
        description="Public/generic emails explicitly present in the source signals (no guessing).",
    )
    leadership: list[RawLeader] = Field(
        default_factory=list,
        description="Key founders, executives, or leadership members mentioned in the text.",
    )
    llm_confidence: float = Field(
        description="Self-assessed extraction completeness score between 0.0 and 1.0."
    )


class SearchLeadersOutput(BaseModel):
    leadership: list[RawLeader] = Field(
        default_factory=list,
        description="Founders/executives extracted strictly from the provided search results.",
    )


class Leader(BaseModel):
    name: str
    role: str
    linkedin_url: Optional[str] = None
    source: Literal["website", "web_search"]
    source_url: Optional[str] = None


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    estimated_paid_tier_cost_usd: float = 0.0
    actual_cost_usd: float = 0.0


class DomainResult(BaseModel):
    domain: str
    company_name: Optional[str] = None
    status: Literal["success", "partial", "failed"]
    company_overview: Optional[str] = None
    target_audience_icp: Optional[str] = None
    contact_emails: list[str] = Field(default_factory=list)
    linkedin_company_url: Optional[str] = None
    leadership: list[Leader] = Field(default_factory=list)
    confidence_score: float = 0.0
    confidence_breakdown: dict[str, float] = Field(default_factory=dict)
    pages_fetched: list[str] = Field(default_factory=list)
    pages_failed: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)