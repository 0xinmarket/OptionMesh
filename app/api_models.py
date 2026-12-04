"""Typed public HTTP contracts that are independent from route wiring."""
from __future__ import annotations

from pydantic import BaseModel, Field


class VolatilityIndexTermResponse(BaseModel):
    expiry: str
    dte: float | None
    strike_count: int
    forward: float | None
    k0: float | None
    strike_min: float | None
    strike_max: float | None
    venues: list[str]
    reason: str | None = None


class VolatilityIndexCurrentResponse(BaseModel):
    vi: float | None = None
    rv: float | None = None
    vi30: float | None
    rv30: float | None
    drift_vol_points: float | None
    variance_risk_premium: float | None


class VolatilityIndexConsolidatedResponse(BaseModel):
    value: float | None
    state: str
    venues: list[str]
    near_term: VolatilityIndexTermResponse | None
    next_term: VolatilityIndexTermResponse | None
    reason: str | None = None


class VolatilityIndexVenueResponse(BaseModel):
    venue: str
    index_name: str
    value: float | None
    difference_to_consolidated: float | None
    state: str
    updated_at: str | None
    near_term: VolatilityIndexTermResponse | None
    next_term: VolatilityIndexTermResponse | None
    reason: str | None = None


class VolatilityIndexHistoryResponse(BaseModel):
    timestamp: str | None
    vi: float | None = None
    rv: float | None = None
    vi30: float | None
    rv30: float | None
    drift_vol_points: float | None
    variance_risk_premium: float | None
    state: str


class VolatilityIndexMethodologyResponse(BaseModel):
    family: str
    version: str
    year_days: int
    risk_free_rate: float
    rv_sampling: str | None
    target_days: float


class VolatilityIndexQualityResponse(BaseModel):
    state: str
    warnings: list[str]
    coverage_from: str | None
    coverage_to: str | None


class VolatilityIndexCoverageResponse(BaseModel):
    requested_venues: list[str]
    candidate_venues: list[str]
    contributing_venues: list[str]
    unavailable_by_venue: dict[str, str]
    near_term_contributors: list[str]
    next_term_contributors: list[str]
    eligible_strikes: int


class VolatilityPriceHistoryResponse(BaseModel):
    sampling: str | None
    rows: int
    coverage_from: str | None
    coverage_to: str | None
    expected_coverage_days: float
    completeness_state: str
    source: str


class VolatilityIndexMetaResponse(BaseModel):
    index_coverage: VolatilityIndexCoverageResponse
    price_history: VolatilityPriceHistoryResponse


class VolatilityHistoryPointResponse(BaseModel):
    timestamp: str
    value: float
    resolution_seconds: int
    source: str
    sampling: str
    method: str | None = None


class VolatilityIndependentHistoryResponse(BaseModel):
    scope: str = "recorded"
    method: str | None = None
    batch_id: str | None = None
    published_at: str | None = None
    venues: list[str] = Field(default_factory=list)
    cadence_seconds: int | None = None
    validated_days: int = 0
    gap_reasons: dict[str, int] = Field(default_factory=dict)
    progress: dict[str, object] = Field(default_factory=dict)
    series: dict[str, list[VolatilityHistoryPointResponse]]
    coverage: dict[str, dict[str, str | int | None]]
    replay_state: str
    price_rows: int
    price_rows_required: int
    limitation: str | None = None


class VolatilityIndexResponse(BaseModel):
    updating: bool = False
    current_error: bool = False
    history_scope: str = "recorded"
    historical: VolatilityIndependentHistoryResponse | None = None
    mode: str
    generation_id: str
    published_at: str
    selected_venues: list[str]
    meta: VolatilityIndexMetaResponse
    symbol: str
    index_name: str
    display_name: str
    history_scope_id: str
    target_days: float
    timestamp: str
    data_age_seconds: float | None
    current: VolatilityIndexCurrentResponse
    consolidated: VolatilityIndexConsolidatedResponse
    by_venue: list[VolatilityIndexVenueResponse]
    history: list[VolatilityIndexHistoryResponse]
    methodology: VolatilityIndexMethodologyResponse
    quality: VolatilityIndexQualityResponse
