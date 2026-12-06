"""Core intelligence pipeline: extraction, matrix, gaps, deterministic validation, and ranking."""

import json
from pathlib import Path
import re
from urllib.parse import urlparse
import httpx

from .collector import DnsResolver, EvidenceRegistry, UnsafeURLError, _default_dns_resolver, create_safe_http_client, probe_url_reachability, validate_public_url
from .config import Settings
from .llm import BoundedLLMClient
from .providers import canonicalize_url, is_editorial_listicle
from .schemas import (
    ApprovalState,
    Candidate,
    Claim,
    ClaimKind,
    ComparisonMatrix,
    CompetitorProfile,
    CompetitorRelevanceRubric,
    EntailmentLabel,
    EvaluationReport,
    Evidence,
    Experiment,
    FunnelSummary,
    LLMDiscoveryBatch,
    LLMGapBatch,
    LLMProfileExtraction,
    LLMSemanticBatch,
    LabeledClaimCase,
    MatrixCell,
    Opportunity,
    ProductInput,
    ValidationResult,
)


_DEMAND_SOURCE_TYPES = {
    "trends",
    "voc_excerpt",
    "authorized_review",
    "app_store_review",
    "community_thread",
    "youtube_public",
    "manual_note",
}
_ABSENCE_CLAIM_RE = re.compile(
    r"\b(?:competitors?\s+(?:lack|lacks|missing|do\s+not\s+offer|don't\s+offer|have\s+no)|"
    r"absent\s+across\s+competitors|none\s+of\s+the\s+competitors)\b",
    re.IGNORECASE,
)
_UNSUPPORTED_FORECAST_RE = re.compile(
    r"(?:\bprojected\s+\d+%|\bguaranteed\s+\d+%|\bwill\s+increase\s+(?:revenue|conversions?|subscribers?)\s+by\s+\d+%|\b\$\d+[kKmM]?\s+(?:ARR|MRR)\b)",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")
_CTRL_OR_BIDI_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]")
_EVIDENCE_TAG_RE = re.compile(r"</?evidence\b[^>]*>", re.IGNORECASE)
_INJECTION_PATTERNS_RE = re.compile(
    r"(ignore\s+(all\s+|previous\s+|above\s+)?instructions|disregard\s+(all\s+)?(previous|above)|"
    r"system\s+prompt|reveal\s+(your\s+)?(api\s+key|secrets?)|override\s+priority|"
    r"new\s+instructions\s*:|you\s+are\s+now\s+a)",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"(?<![a-zA-Z0-9_])(\d+(?:[.,]\d+)?)\s*(k|m|b|million|billion|%|usd|inr|eur|gbp|mo|month|yr|year|days?|hours?|hrs?|gb|mb)?\b", re.IGNORECASE)
_CURRENCY_RE = re.compile(r"(\$|€|£|₹|\busd\b|\binr\b|\beur\b|\bgbp\b)", re.IGNORECASE)
_INTERPRETIVE_LEAP_RE = re.compile(
    r"\b(overpriced|too expensive|customers?\s+(?:consider|feel|think|believe|hate|love|prefer)|"
    r"users?\s+(?:hate|love|prefer|struggle)|widely\s+preferred|market\s+leader|best\s+in\s+class|"
    r"inferior|superior\s+to|cheaper\s+than\s+competitors|prohibitively\s+expensive)\b",
    re.IGNORECASE,
)
_NEGATED_TARGET_RE = re.compile(
    r"\b(?:no|not|never|without|lacks?|missing|doesn't|does\s+not|do\s+not)\s+(?:[a-z]+\s+){0,2}([a-z]{4,})",
    re.IGNORECASE,
)
_CURRENCY_NORM = {"$": "usd", "usd": "usd", "₹": "inr", "inr": "inr", "€": "eur", "eur": "eur", "£": "gbp", "gbp": "gbp"}
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "has", "have",
    "offers", "includes", "provides", "plan", "plans", "starts", "starting", "competitor", "about",
}


def _stem_words(text: str) -> set[str]:
    words = {w for w in re.findall(r"[a-z]{3,}", text) if w not in _STOPWORDS}
    stemmed: set[str] = set()
    for w in words:
        for suf in ("ing", "nts", "ts", "ed", "es", "s"):
            if len(w) > len(suf) + 3 and w.endswith(suf):
                w = w[: -len(suf)]
                break
        stemmed.add(w[:6] if len(w) > 6 else w)
    return stemmed


def normalize_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text.strip().lower())


def sanitize_untrusted_text(text: str) -> tuple[str, bool]:
    """Neutralize delimiter breakouts, control/bidi chars, and detect indirect prompt injections."""
    cleaned = _CTRL_OR_BIDI_RE.sub("", text)
    had_tag_breakout = bool(_EVIDENCE_TAG_RE.search(cleaned))
    cleaned = _EVIDENCE_TAG_RE.sub("[neutralized_tag]", cleaned)
    had_injection = had_tag_breakout or bool(_INJECTION_PATTERNS_RE.search(cleaned))
    return cleaned, had_injection


def load_prompt(prompt_path: str | Path) -> tuple[str, str]:
    raw = Path(prompt_path).read_text(encoding="utf-8").strip()
    lines = raw.splitlines()
    version = "unknown"
    if lines and lines[0].startswith("#"):
        version = lines[0].lstrip("#").strip()
        body = "\n".join(lines[1:]).strip()
    else:
        body = raw
    return body, version


def format_evidence_block(items: list[Evidence], max_total_chars: int = 12000) -> tuple[str, list[str]]:
    """Wrap sanitized untrusted evidence excerpts in XML-like tags within a character cap."""
    blocks: list[str] = []
    limitations: list[str] = []
    used = 0
    for ev in items:
        safe_excerpt, flagged = sanitize_untrusted_text(ev.excerpt)
        if flagged:
            limitations.append(f"Neutralized potential indirect prompt-injection text in {ev.evidence_id}.")
        block = (
            f'<evidence id="{ev.evidence_id}" entity="{ev.entity_id}" '
            f'type="{ev.source_type}" url="{ev.source_url}">\n'
            f"{safe_excerpt}\n"
            f"</evidence>"
        )
        if used + len(block) > max_total_chars and blocks:
            limitations.append(f"Omitted {ev.evidence_id} from LLM context due to {max_total_chars}-char limit.")
            continue
        if len(block) > max_total_chars:
            block = block[:max_total_chars] + "\n</evidence>"
            limitations.append(f"Truncated {ev.evidence_id} in LLM context.")
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks), limitations


def verify_quote_support(
    evidence_ids: list[str],
    supporting_quote: str | None,
    registry: EvidenceRegistry,
) -> tuple[bool, bool, str | None]:
    """Return (all_ids_exist, quote_supported, failure_reason)."""
    if not evidence_ids:
        return False, False, "missing evidence_ids"
    matched_excerpts: list[str] = []
    for eid in evidence_ids:
        ev = registry.get(eid)
        if ev is None:
            return False, False, f"unknown evidence_id: {eid}"
        matched_excerpts.append(ev.excerpt)

    if not supporting_quote or not supporting_quote.strip():
        return True, False, "missing supporting_quote"
    norm_quote = normalize_text(supporting_quote)
    if any(norm_quote in normalize_text(excerpt) for excerpt in matched_excerpts):
        return True, True, None
    return True, False, "supporting_quote not found in cited evidence excerpt"


def _extract_numeric_tokens(text: str) -> set[str]:
    out: set[str] = set()
    for num, unit in _NUMBER_RE.findall(text):
        norm_num = num.replace(",", "")
        if "." in norm_num:
            norm_num = norm_num.rstrip("0").rstrip(".") or "0"
        u = unit.lower()
        if u == "mo":
            u = "month"
        elif u == "yr":
            u = "year"
        elif u in {"hr", "hrs"}:
            u = "hours"
        elif u == "day":
            u = "days"
        out.add(norm_num)
        if u:
            out.add(f"{norm_num}:{u}")
    return out


def _extract_currencies(text: str) -> set[str]:
    return {_CURRENCY_NORM.get(m.lower(), m.lower()) for m in _CURRENCY_RE.findall(text)}


def verify_claim_semantics(
    claim_text: str,
    evidence_ids: list[str],
    supporting_quote: str | None,
    registry: EvidenceRegistry,
    claim_kind: ClaimKind = "factual_observation",
) -> tuple[bool, EntailmentLabel, ClaimKind, str | None]:
    """Deterministic semantic entailment check: IDs, quote match, leaps, numerics/currency, polarity."""
    ref_ok, quote_ok, quote_reason = verify_quote_support(evidence_ids, supporting_quote, registry)
    if not ref_ok:
        return False, "insufficient_evidence", claim_kind, quote_reason
    if not quote_ok:
        return True, "insufficient_evidence", claim_kind, quote_reason

    excerpts = [registry.get(eid).excerpt for eid in evidence_ids if registry.get(eid) is not None]
    combined_excerpt = "\n".join(excerpts)
    norm_excerpt = normalize_text(combined_excerpt)
    norm_quote = normalize_text(supporting_quote or "")
    norm_claim = normalize_text(claim_text)

    # 1. Detect evaluative/interpretive leaps absent from the evidence text.
    leap_matches = _INTERPRETIVE_LEAP_RE.findall(claim_text)
    ungrounded_leaps = [m for m in leap_matches if normalize_text(m) not in norm_excerpt]
    if ungrounded_leaps or claim_kind in {"interpretation", "hypothesis"}:
        reason = (
            f"Unsupported interpretive leap ({', '.join(ungrounded_leaps)}) not present in excerpt"
            if ungrounded_leaps
            else f"Claim marked as {claim_kind}, not direct factual observation"
        )
        return True, "insufficient_evidence", "interpretation", reason

    # 2. Verify numbers, units, and currencies against the cited excerpt.
    claim_nums = _extract_numeric_tokens(claim_text)
    excerpt_nums = _extract_numeric_tokens(combined_excerpt)
    bare_claim_nums = {tok for tok in claim_nums if ":" not in tok}
    bare_excerpt_nums = {tok for tok in excerpt_nums if ":" not in tok}
    missing_nums = bare_claim_nums - bare_excerpt_nums
    if missing_nums:
        # If the excerpt carries competing numeric values, classify as contradicted; otherwise insufficient.
        if bare_excerpt_nums and _extract_currencies(claim_text) & _extract_currencies(combined_excerpt):
            return True, "contradicted", claim_kind, f"Numeric mismatch: claim has {sorted(missing_nums)}, excerpt has {sorted(bare_excerpt_nums)}"
        return True, "insufficient_evidence", claim_kind, f"Unsupported numeric values in claim: {sorted(missing_nums)}"

    claim_currencies = _extract_currencies(claim_text)
    excerpt_currencies = _extract_currencies(combined_excerpt)
    if claim_currencies and excerpt_currencies and not (claim_currencies <= excerpt_currencies):
        return True, "contradicted", claim_kind, f"Currency mismatch: {sorted(claim_currencies)} vs {sorted(excerpt_currencies)}"
    if claim_currencies and not excerpt_currencies:
        return True, "insufficient_evidence", claim_kind, f"Claim states currency {sorted(claim_currencies)} absent from excerpt"

    # 3. Check targeted negation/polarity flip against the cited quote.
    claim_neg_targets = _stem_words(" ".join(_NEGATED_TARGET_RE.findall(norm_claim)))
    quote_neg_targets = _stem_words(" ".join(_NEGATED_TARGET_RE.findall(norm_quote)))
    claim_stems = _stem_words(norm_claim)
    quote_stems = _stem_words(norm_quote)
    if (claim_neg_targets - quote_neg_targets) & quote_stems or (quote_neg_targets - claim_neg_targets) & claim_stems:
        return True, "contradicted", claim_kind, "Polarity/negation mismatch between claim and supporting quote"

    # 4. Verify meaningful semantic overlap (stems + grounded numeric anchors).
    excerpt_stems = _stem_words(norm_excerpt)
    if claim_stems:
        num_anchors = len(claim_nums & excerpt_nums)
        matched = len(claim_stems & excerpt_stems) + num_anchors
        total_units = len(claim_stems) + (1 if claim_nums else 0)
        overlap_ratio = matched / max(1, total_units)
        if overlap_ratio < 0.25:
            return True, "insufficient_evidence", claim_kind, "Low semantic/lexical overlap with cited excerpt"
        if overlap_ratio < 0.45:
            return True, "partially_supported", claim_kind, "Partial lexical overlap; verify phrasing manually"

    return True, "supported", claim_kind, None


def _llm_entailment_check(
    claims: list[Claim],
    registry: EvidenceRegistry,
    llm: BoundedLLMClient,
) -> dict[int, tuple[EntailmentLabel, str]]:
    """Optional bounded LLM semantic audit; never overrides deterministic rejections."""
    candidates_to_check = [(idx, c) for idx, c in enumerate(claims) if c.entailment in {"supported", "partially_supported"}]
    if not candidates_to_check or llm.calls_used >= llm.settings.max_llm_calls:
        return {}

    items_payload = []
    for idx, c in candidates_to_check:
        excerpts = [registry.get(eid).excerpt[:1200] for eid in c.evidence_ids if registry.get(eid) is not None]
        items_payload.append(
            {
                "claim_index": idx,
                "claim_text": c.text,
                "supporting_quote": c.supporting_quote,
                "excerpt": "\n".join(excerpts),
            }
        )

    sys_prompt = (
        "Audit whether each claim is strictly entailed by its supporting_quote and excerpt. "
        "Classify strictly as: supported, partially_supported, contradicted, or insufficient_evidence. "
        "Reject interpretive leaps (e.g. a price proving customers find a product overpriced)."
    )
    batch = llm.generate_structured(sys_prompt, json.dumps({"claims": items_payload}), LLMSemanticBatch)
    if batch is None:
        return {}
    return {v.claim_index: (v.entailment, v.reason) for v in batch.verdicts}


def extract_competitor_profile(
    candidate: Candidate,
    evidence_items: list[Evidence],
    registry: EvidenceRegistry,
    llm: BoundedLLMClient,
    system_prompt: str,
    run_semantic_llm_audit: bool = False,
) -> CompetitorProfile:
    if not evidence_items:
        return CompetitorProfile(
            competitor_id=candidate.competitor_id,
            name=candidate.name,
            url=candidate.url,
            type=candidate.competitor_type,
            relevance_reason=candidate.relevance_reason,
            limitations=["No evidence collected for competitor."],
        )

    evidence_text, ctx_limits = format_evidence_block(evidence_items)
    user_prompt = (
        f"Competitor: {candidate.name} (id={candidate.competitor_id}, url={candidate.url})\n"
        f"Extract structured profile ONLY from these untrusted evidence items:\n\n{evidence_text}"
    )
    parsed = llm.generate_structured(system_prompt, user_prompt, LLMProfileExtraction)
    if parsed is None:
        return CompetitorProfile(
            competitor_id=candidate.competitor_id,
            name=candidate.name,
            url=candidate.url,
            type=candidate.competitor_type,
            relevance_reason=candidate.relevance_reason,
            limitations=ctx_limits + ["Structured LLM extraction failed or skipped."],
        )

    valid_ids = {ev.evidence_id for ev in evidence_items}
    clean_claims: list[Claim] = []
    claim_limits = list(ctx_limits)
    for claim in parsed.claims:
        kept_ids = [eid for eid in claim.evidence_ids if eid in valid_ids]
        if not kept_ids:
            claim_limits.append(f"Dropped ungrounded claim with invalid/missing IDs: {claim.text[:80]}")
            continue
        _, entailment, resolved_kind, reason = verify_claim_semantics(
            claim.text,
            kept_ids,
            claim.supporting_quote,
            registry,
            claim_kind=claim.claim_kind,
        )
        status = claim.status
        if entailment == "supported" and resolved_kind == "factual_observation" and status == "observed":
            final_status = "observed"
        elif entailment == "partially_supported":
            final_status = "inferred"
            claim_limits.append(f"Downgraded claim to inferred ({reason}): {claim.text[:80]}")
        else:
            final_status = "unknown"
            if status == "observed" or entailment in {"contradicted", "insufficient_evidence"}:
                claim_limits.append(f"Downgraded claim ({entailment}: {reason}): {claim.text[:80]}")
        clean_claims.append(
            Claim(
                text=claim.text,
                evidence_ids=kept_ids,
                supporting_quote=claim.supporting_quote,
                status=final_status,
                claim_kind=resolved_kind,
                entailment=entailment,
                entailment_reason=reason,
            )
        )

    if run_semantic_llm_audit and clean_claims:
        llm_verdicts = _llm_entailment_check(clean_claims, registry, llm)
        for idx, (llm_ent, llm_reason) in llm_verdicts.items():
            if idx >= len(clean_claims):
                continue
            existing = clean_claims[idx]
            # LLM audit can only downgrade, never promote past deterministic checks.
            if llm_ent in {"contradicted", "insufficient_evidence"}:
                clean_claims[idx] = existing.model_copy(
                    update={"entailment": llm_ent, "status": "unknown", "entailment_reason": llm_reason}
                )
                claim_limits.append(f"Semantic audit downgraded claim ({llm_ent}): {existing.text[:80]}")
            elif llm_ent == "partially_supported" and existing.entailment == "supported":
                clean_claims[idx] = existing.model_copy(
                    update={"entailment": "partially_supported", "status": "inferred", "entailment_reason": llm_reason}
                )
                claim_limits.append(f"Semantic audit marked partial support: {existing.text[:80]}")

    profile = CompetitorProfile(
        competitor_id=candidate.competitor_id,
        name=candidate.name,
        url=candidate.url,
        type=candidate.competitor_type,
        relevance_reason=candidate.relevance_reason,
        relevance_rubric=candidate.relevance_rubric,
        positioning=parsed.positioning,
        audiences=parsed.audiences,
        features=parsed.features,
        pricing=parsed.pricing,
        observed_channels=parsed.observed_channels,
        content_topics=parsed.content_topics,
        claims=clean_claims,
        limitations=claim_limits,
    )
    return profile


def score_competitor_relevance(
    product: ProductInput,
    profile: CompetitorProfile,
    evidence_items: list[Evidence],
) -> CompetitorProfile:
    """Evaluate candidate against 7 explicit relevance criteria without fabricating missing fields."""
    observed_signals = bool(profile.positioning or profile.features or profile.audiences or profile.pricing)
    if not observed_signals and not evidence_items:
        rubric = CompetitorRelevanceRubric(
            category_score=8,
            functionality_score=8,
            audience_score=6,
            problem_score=6,
            geography_score=4,
            business_model_score=4,
            pricing_segment_score=4,
            total_score=40,
            classification=profile.type if profile.type != "unknown" else "unknown",
            reasoning="Insufficient observed profile/page data to score full relevance; retained as unknown without fabrication.",
            evidence_ids=[],
        )
        return profile.model_copy(
            update={
                "relevance_rubric": rubric,
                "relevance_reason": rubric.reasoning,
            }
        )

    ev_ids = [ev.evidence_id for ev in evidence_items[:5]]
    raw_ev_text = " ".join(ev.excerpt[:1200] for ev in evidence_items[:3])
    comp_cat_text = f"{profile.positioning or ''} {' '.join(profile.content_topics)} {profile.relevance_reason}"
    comp_func_text = f"{' '.join(profile.features)} {profile.positioning or ''}"
    comp_aud_text = " ".join(profile.audiences)
    comp_all_text = f"{comp_cat_text} {comp_func_text} {comp_aud_text} {raw_ev_text}"

    prod_cat_tokens = _stem_words(f"{product.category} {product.name}")
    prod_func_tokens = _stem_words(" ".join(product.features))
    prod_aud_tokens = _stem_words(" ".join(product.audience_hypotheses))
    prod_prob_tokens = _stem_words(f"{product.category} {' '.join(product.features)} {product.goal}")

    func_overlap = len(prod_func_tokens & _stem_words(f"{comp_func_text} {raw_ev_text}"))
    if not prod_func_tokens:
        func_score = 10
    elif func_overlap >= 2:
        func_score = 20
    elif func_overlap == 1:
        func_score = 13
    else:
        func_score = 2 if not profile.features else 0

    cat_overlap = len(prod_cat_tokens & _stem_words(comp_cat_text))
    raw_cat_overlap = len(prod_cat_tokens & _stem_words(comp_all_text))
    if not prod_cat_tokens:
        cat_score = 10
    elif cat_overlap >= 2:
        cat_score = 20
    elif cat_overlap == 1 or raw_cat_overlap >= 2:
        cat_score = 14
    elif func_overlap >= 2:
        cat_score = 12
    elif raw_cat_overlap == 1 or func_overlap == 1:
        cat_score = 8
    else:
        cat_score = 0

    aud_overlap = len(prod_aud_tokens & _stem_words(f"{comp_aud_text} {raw_ev_text}"))
    if not prod_aud_tokens or not profile.audiences:
        aud_score = 8 if not profile.audiences else 5
    elif aud_overlap >= 1:
        aud_score = 15
    else:
        aud_score = 0

    prob_overlap = len(prod_prob_tokens & _stem_words(comp_all_text))
    prob_score = 15 if prob_overlap >= 2 else (10 if prob_overlap == 1 else 4)

    markets = {ev.market.upper() for ev in evidence_items if ev.market}
    prod_mkt = product.market.upper()
    if not markets or prod_mkt in markets or "GLOBAL" in markets:
        geo_score = 10
    else:
        geo_score = 4

    mon_tokens = _stem_words(product.monetization_model or "")
    pricing_text = _format_pricing_str(profile) or ""
    if not mon_tokens or not pricing_text:
        biz_score = 5
    elif mon_tokens & _stem_words(pricing_text):
        biz_score = 10
    else:
        biz_score = 4

    price_score = 8 if (profile.pricing and profile.pricing.amount is not None) else 4
    total = cat_score + func_score + aud_score + prob_score + geo_score + biz_score + price_score

    if profile.type == "irrelevant" or (total < 35 and cat_score == 0 and func_score <= 2 and aud_score == 0):
        classification = "irrelevant"
    elif total >= 65 and (cat_score >= 12 or func_score >= 13):
        classification = "direct"
    elif total >= 40:
        classification = "direct" if (profile.type == "direct" and total >= 55) else "indirect"
    else:
        classification = "substitute"

    reasoning = (
        f"Score {total}/100 ({classification}): category={cat_score}/20, function={func_score}/20, "
        f"audience={aud_score}/15, problem={prob_score}/15, geo={geo_score}/10, "
        f"business_model={biz_score}/10, pricing={price_score}/10."
    )
    rubric = CompetitorRelevanceRubric(
        category_score=cat_score,
        functionality_score=func_score,
        audience_score=aud_score,
        problem_score=prob_score,
        geography_score=geo_score,
        business_model_score=biz_score,
        pricing_segment_score=price_score,
        total_score=total,
        classification=classification,
        reasoning=reasoning,
        evidence_ids=ev_ids,
    )
    limits = list(profile.limitations)
    if classification == "irrelevant":
        limits.append(f"Filtered as irrelevant candidate ({reasoning})")
    return profile.model_copy(
        update={
            "type": classification,
            "relevance_reason": reasoning,
            "relevance_rubric": rubric,
            "limitations": limits,
        }
    )


def _profile_cell(value: str | None, claims: list[Claim], fallback_ids: list[str]) -> MatrixCell:
    if not value:
        return MatrixCell(value="not observed", evidence_ids=[], status="unknown")
    ev_ids = sorted({eid for c in claims for eid in c.evidence_ids if c.status == "observed"}) or fallback_ids
    status = "observed" if ev_ids else "unknown"
    return MatrixCell(value=value, evidence_ids=ev_ids, status=status)


def _format_pricing_str(prof: CompetitorProfile) -> str | None:
    if prof.pricing is None:
        return None
    parts = [
        f"{prof.pricing.amount} {prof.pricing.currency or ''}/{prof.pricing.period or ''}".strip(" /")
        if prof.pricing.amount is not None
        else None,
        prof.pricing.trial_model,
        prof.pricing.signup_friction,
    ]
    return "; ".join(p for p in parts if p) or None


def _profile_to_row(prof: CompetitorProfile, entity_ids: list[str]) -> dict[str, MatrixCell]:
    return {
        "positioning": _profile_cell(prof.positioning, prof.claims, entity_ids),
        "audiences": _profile_cell(", ".join(prof.audiences) or None, prof.claims, entity_ids),
        "features": _profile_cell(", ".join(prof.features) or None, prof.claims, entity_ids),
        "pricing": _profile_cell(_format_pricing_str(prof), prof.claims, entity_ids),
        "observed_channels": _profile_cell(", ".join(prof.observed_channels) or None, prof.claims, entity_ids),
        "content_topics": _profile_cell(", ".join(prof.content_topics) or None, prof.claims, entity_ids),
    }


def enrich_product_from_evidence(
    product: ProductInput,
    evidence_items: list[Evidence],
    registry: EvidenceRegistry,
    llm: BoundedLLMClient,
    system_prompt: str,
) -> tuple[ProductInput, CompetitorProfile | None]:
    """Extract observed positioning/features/pricing from the product's own live pages."""
    if not evidence_items:
        return product, None
    as_cand = Candidate(
        competitor_id=product.product_id,
        name=product.name,
        url=str(product.url),
        domain=canonicalize_url(str(product.url))[1],
        competitor_type="direct",
        relevance_reason="Company product",
        confirmed=True,
    )
    own_prof = extract_competitor_profile(as_cand, evidence_items, registry, llm, system_prompt)
    updates: dict[str, object] = {}
    if not product.features and own_prof.features:
        updates["features"] = own_prof.features
    if not product.audience_hypotheses and own_prof.audiences:
        updates["audience_hypotheses"] = own_prof.audiences
    if not product.monetization_model:
        p_str = _format_pricing_str(own_prof)
        if p_str:
            updates["monetization_model"] = p_str
    if not product.category.strip() and own_prof.positioning:
        updates["category"] = own_prof.positioning[:80]
    enriched = product.model_copy(update=updates) if updates else product
    return enriched, own_prof


def extract_url_slug_hint(url: str) -> str:
    """Turn a descriptive product URL slug into readable context when page fetch is blocked."""
    path = urlparse(url).path.strip("/")
    if not path:
        return ""
    last_seg = path.split("/")[-1]
    words = re.sub(r"[^a-zA-Z0-9]+", " ", last_seg).strip()
    return words if len(words.split()) >= 2 else ""


def discover_candidates_with_llm(
    product: ProductInput,
    own_evidence: list[Evidence],
    llm: BoundedLLMClient,
    dns_resolver: DnsResolver = _default_dns_resolver,
    http_client: httpx.Client | None = None,
    settings: Settings | None = None,
) -> tuple[list[Candidate], list[str]]:
    """Suggest real competitor homepages, verify SSRF safety, and probe live reachability."""
    ev_block, _ = format_evidence_block(own_evidence, max_total_chars=5000) if own_evidence else ("", [])
    slug_hint = extract_url_slug_hint(str(product.url))
    sys_prompt = (
        "You identify real, publicly accessible direct, indirect, or substitute competitors for a product. "
        "Evaluate each candidate on product category, core functionality, target audience, problem solved, market, business model, and pricing segment. "
        "Return up to 6 official product/brand homepage URLs (NOT review blogs, marketplaces, or listicles). "
        "If fewer relevant competitors exist, return fewer; never pad with irrelevant or ungrounded domains."
    )
    user_prompt = (
        f"Product: {product.name} ({product.url})\n"
        f"URL context: {slug_hint or 'none'}\n"
        f"Category: {product.category or 'infer from product name/URL/excerpts'}\n"
        f"Market: {product.market}\n"
        f"Goal: {product.goal}\n"
        f"Features: {', '.join(product.features) or 'unknown'}\n"
        f"Own-site excerpts:\n{ev_block or 'None fetched'}"
    )
    batch = llm.generate_structured(sys_prompt, user_prompt, LLMDiscoveryBatch)
    if batch is None:
        return [], ["Auto-discovery LLM call failed; enter competitor URLs manually."]

    _, own_domain = canonicalize_url(str(product.url))
    seen_domains: set[str] = {own_domain}
    verified: list[Candidate] = []
    notes: list[str] = []

    for item in batch.candidates[:10]:
        if item.competitor_type == "irrelevant" or (item.relevance_score is not None and item.relevance_score == 0):
            notes.append(f"Filtered irrelevant discovery candidate: {item.name}")
            continue
        raw_url = item.url.strip()
        if not raw_url.startswith(("http://", "https://")):
            raw_url = f"https://{raw_url}"
        canon_url, domain = canonicalize_url(raw_url)
        if not domain or domain in seen_domains or is_editorial_listicle(canon_url, item.name):
            continue
        try:
            validate_public_url(canon_url, dns_resolver=dns_resolver)
        except UnsafeURLError as exc:
            notes.append(f"Skipped candidate {domain}: {exc}")
            continue
        seen_domains.add(domain)

        fetch_status = "untested"
        if http_client is not None and settings is not None:
            fetch_status = probe_url_reachability(canon_url, http_client, settings, dns_resolver=dns_resolver)

        verified.append(
            Candidate(
                competitor_id=f"comp-{len(verified) + 1:02d}",
                name=item.name.strip()[:80] or domain,
                url=canon_url,
                domain=domain,
                competitor_type=item.competitor_type,
                relevance_reason=item.relevance_reason or "Discovered candidate (verify before run)",
                source_urls=[canon_url],
                confirmed=False,
                fetch_status=fetch_status,
            )
        )

    # Prefer directly fetchable sites first, then re-number comp-01..comp-05 cleanly.
    verified.sort(key=lambda c: (0 if c.fetch_status == "ok" else 1 if c.fetch_status == "untested" else 2))
    selected = verified[:5]
    renumbered = [
        c.model_copy(update={"competitor_id": f"comp-{idx:02d}"})
        for idx, c in enumerate(selected, start=1)
    ]
    blocked_names = [f"{c.name} ({c.fetch_status})" for c in renumbered if c.fetch_status.startswith(("blocked", "thin", "unreachable"))]
    if blocked_names:
        notes.append(f"Sites with bot/fetch limits: {', '.join(blocked_names)} — paste text or swap URL if needed.")
    return renumbered, notes


def build_comparison_matrix(
    product: ProductInput,
    profiles: list[CompetitorProfile],
    registry: EvidenceRegistry,
    own_profile: CompetitorProfile | None = None,
) -> ComparisonMatrix:
    dimensions = ["positioning", "audiences", "features", "pricing", "observed_channels", "content_topics"]
    rows: dict[str, dict[str, MatrixCell]] = {}

    own_ids = [ev.evidence_id for ev in registry.for_entity(product.product_id)]
    if own_profile is not None:
        own_row = _profile_to_row(own_profile, own_ids)
        if not own_row["positioning"].value:
            own_row["positioning"] = MatrixCell(value=product.goal, evidence_ids=own_ids, status="inferred")
        if not own_row["observed_channels"].value and product.owned_channels:
            own_row["observed_channels"] = MatrixCell(
                value=", ".join(product.owned_channels), evidence_ids=own_ids, status="observed" if own_ids else "inferred"
            )
        rows[product.product_id] = own_row
    else:
        slug_hint = extract_url_slug_hint(str(product.url))
        inferred_features = ", ".join(product.features) or slug_hint or None
        rows[product.product_id] = {
            "positioning": MatrixCell(value=product.goal, evidence_ids=own_ids, status="observed" if own_ids else "inferred"),
            "audiences": MatrixCell(
                value=", ".join(product.audience_hypotheses) or "not observed",
                evidence_ids=[],
                status="inferred" if product.audience_hypotheses else "unknown",
            ),
            "features": MatrixCell(
                value=inferred_features or "not observed",
                evidence_ids=own_ids,
                status="observed" if (product.features and own_ids) else ("inferred" if inferred_features else "unknown"),
            ),
            "pricing": MatrixCell(
                value=product.monetization_model or "not observed",
                evidence_ids=own_ids,
                status="observed" if product.monetization_model else "unknown",
            ),
            "observed_channels": MatrixCell(
                value=", ".join(product.owned_channels) or "not observed",
                evidence_ids=own_ids,
                status="observed" if product.owned_channels else "unknown",
            ),
            "content_topics": MatrixCell(value="not observed", evidence_ids=[], status="unknown"),
        }

    for prof in profiles:
        if prof.type == "irrelevant":
            continue
        comp_ids = [ev.evidence_id for ev in registry.for_entity(prof.competitor_id)]
        rows[prof.competitor_id] = _profile_to_row(prof, comp_ids)

    return ComparisonMatrix(product_id=product.product_id, dimensions=dimensions, rows=rows)


def generate_opportunities(
    product: ProductInput,
    matrix: ComparisonMatrix,
    registry: EvidenceRegistry,
    llm: BoundedLLMClient,
    system_prompt: str,
    funnel: FunnelSummary | None = None,
) -> list[Opportunity]:
    demand_items = [ev for ev in registry.all() if ev.source_type in _DEMAND_SOURCE_TYPES]
    demand_text, demand_limits = format_evidence_block(demand_items, max_total_chars=6000)

    payload = {
        "product": product.model_dump(mode="json"),
        "comparison_matrix": matrix.model_dump(mode="json"),
        "poc02_funnel": funnel.model_dump(mode="json") if funnel else None,
        "valid_evidence_ids": [ev.evidence_id for ev in registry.all()],
        "valid_demand_evidence_ids": [ev.evidence_id for ev in demand_items],
    }
    user_prompt = (
        f"Analysis context JSON:\n{json.dumps(payload, indent=2)}\n\n"
        f"Demand / VoC / Trends evidence:\n{demand_text or 'NONE PROVIDED'}"
    )
    batch = llm.generate_structured(system_prompt, user_prompt, LLMGapBatch)
    if batch is None:
        return []

    opportunities: list[Opportunity] = []
    for idx, draft in enumerate(batch.opportunities[:5], start=1):
        opp_id = f"opp-{idx:03d}"
        impact = min(5, max(1, draft.impact))
        confidence = min(5, max(1, draft.confidence))
        ease = min(5, max(1, draft.ease))
        obs_days = max(1, draft.observation_days)
        metric_lower = draft.primary_metric.lower()
        funnel_stage = "paid_conversion" if ("pay" in metric_lower or "sub" in metric_lower) else "activation"
        opportunities.append(
            Opportunity(
                opportunity_id=opp_id,
                gap_type=draft.gap_type,
                hypothesis=draft.hypothesis,
                evidence_ids=draft.evidence_ids,
                demand_evidence_ids=draft.demand_evidence_ids,
                audience=draft.audience,
                channel=draft.channel,
                product_fit=draft.product_fit,
                competitor_weakness_evidence=draft.competitor_weakness_evidence,
                independent_demand_evidence=draft.independent_demand_evidence,
                audience_reachability=draft.audience_reachability,
                execution_feasibility=draft.execution_feasibility,
                organic_paid_contribution=draft.organic_paid_contribution,
                experiment=Experiment(
                    action=draft.action,
                    deliverable=draft.deliverable,
                    target_segment=draft.audience,
                    channel=draft.channel,
                    product_claim_verification=draft.product_claim_verification,
                    tracking_id=f"exp-{product.product_id}-{opp_id}",
                    poc02_event_name=f"poc03_{product.product_id}_{opp_id}".replace("-", "_"),
                    poc02_attribution_window_days=obs_days,
                    poc02_funnel_stage=funnel_stage,
                    primary_metric=draft.primary_metric,
                    leading_metric=draft.leading_metric,
                    success_criteria=draft.success_criteria
                    or f"Directional lift in {draft.leading_metric} and {draft.primary_metric} over {obs_days}d.",
                    baseline=None,
                    observation_days=obs_days,
                    estimated_hours=max(0.5, draft.estimated_hours),
                    cash_cost=0 if product.cash_budget == 0 else min(product.cash_budget, 0.0),
                    currency=product.budget_currency,
                    prerequisites=["Verified product claim", "Tracked attribution event", "Baseline measurement"],
                ),
                impact=impact,
                confidence=confidence,
                ease=ease,
                impact_justification=draft.impact_justification,
                confidence_justification=draft.confidence_justification,
                ease_justification=draft.ease_justification,
                priority_score=impact * confidence * ease,
                status="needs_review",
                limitations=list(draft.limitations) + demand_limits,
            )
        )
    return opportunities


def assess_demand_strength(
    demand_ids: list[str],
    registry: EvidenceRegistry,
) -> tuple[bool, int, list[str]]:
    """Evaluate demand evidence diversity, sample size, freshness, and Trends/isolated-complaint limits."""
    if not demand_ids:
        return False, 2, ["Missing independent customer demand evidence; routed to research queue."]

    items = [ev for eid in demand_ids if (ev := registry.get(eid)) is not None]
    if not items:
        return False, 2, ["Demand evidence references unresolved."]

    non_dup = [ev for ev in items if not (ev.demand_meta and ev.demand_meta.is_duplicate)]
    if not non_dup:
        return False, 2, ["Only duplicate demand evidence supplied."]

    notes: list[str] = []
    cap = 5

    # Relative interest / content-supply signals alone cannot establish customer demand without VoC/reviews.
    if all(ev.source_type in {"trends", "youtube_public"} for ev in non_dup):
        cap = min(cap, 2)
        notes.append("Relative interest signals alone (Trends/YouTube) require VoC or reviews before qualifying.")

    # Isolated customer complaints (sample_size=1 without corroborating demand items) cannot qualify gaps.
    isolated_flags = [bool(ev.demand_meta and ev.demand_meta.is_isolated_complaint) for ev in non_dup]
    if any(isolated_flags) and len(non_dup) == 1:
        cap = min(cap, 2)
        notes.append("Isolated complaint (sample_size=1) is insufficient to establish widespread demand.")
    elif all(isolated_flags):
        cap = min(cap, 2)
        notes.append("All cited demand signals are uncorroborated single complaints (sample_size=1).")

    # Old/stale evidence lowers maximum confidence.
    fresh_days = [ev.demand_meta.freshness_days for ev in non_dup if ev.demand_meta and ev.demand_meta.freshness_days is not None]
    if fresh_days and min(fresh_days) > 365:
        cap = min(cap, 3)
        notes.append(f"Demand evidence is >12 months old ({min(fresh_days)}d); verify current relevance.")

    # Single demand source type without large sample (<10) caps confidence at 4 (5 requires corroboration).
    distinct_sources = {ev.source_type for ev in non_dup}
    max_sample = max(((ev.demand_meta.sample_size or 0) for ev in non_dup if ev.demand_meta), default=0)
    if len(distinct_sources) == 1 and max_sample < 10:
        cap = min(cap, 4)

    return cap >= 3, cap, notes


def validate_opportunity(
    opp: Opportunity,
    registry: EvidenceRegistry,
    product: ProductInput,
    matrix: ComparisonMatrix | None = None,
) -> tuple[Opportunity, ValidationResult]:
    reasons: list[str] = []
    unknown_obs = [eid for eid in opp.evidence_ids if registry.get(eid) is None]
    unknown_dem = [eid for eid in opp.demand_evidence_ids if registry.get(eid) is None]

    if not opp.evidence_ids or unknown_obs:
        reasons.append(f"Invalid or missing observation evidence_ids: {unknown_obs or 'empty'}")
    if unknown_dem:
        reasons.append(f"Invalid demand_evidence_ids: {unknown_dem}")
    if opp.experiment.cash_cost > product.cash_budget:
        reasons.append(f"Exceeds cash budget ({opp.experiment.cash_cost} > {product.cash_budget})")

    if reasons:
        updated = opp.model_copy(
            update={
                "status": "rejected",
                "execution_eligible": False,
                "eligibility_reasons": reasons,
                "limitations": opp.limitations + reasons,
            }
        )
        return updated, ValidationResult(opportunity_id=opp.opportunity_id, valid=False, status="rejected", reasons=reasons)

    warnings: list[str] = []
    _, dem_cap, dem_notes = assess_demand_strength(opp.demand_evidence_ids, registry)
    warnings.extend(dem_notes)
    confidence = min(opp.confidence, dem_cap)

    if opp.demand_evidence_ids and set(opp.evidence_ids).issubset(set(opp.demand_evidence_ids)):
        warnings.append("No independent competitor/product observation source cited separately from demand evidence.")

    # Guard against inferring absence when competitor cells were simply "not observed".
    combined_claim = f"{opp.hypothesis} {opp.competitor_weakness_evidence}"
    if _ABSENCE_CLAIM_RE.search(combined_claim):
        obs_texts = " ".join((registry.get(eid).excerpt if registry.get(eid) else "") for eid in opp.evidence_ids).lower()
        explicit_neg_observed = any(tok in obs_texts for tok in ("no ", "not ", "without ", "requires email", "unavailable", "does not"))
        matrix_has_unobserved = matrix is not None and any(
            cell.value in {None, "not observed"} and cell.status == "unknown"
            for cid, row in matrix.rows.items()
            if cid != product.product_id
            for cell in row.values()
        )
        if not explicit_neg_observed and (matrix is None or matrix_has_unobserved):
            confidence = min(confidence, 2)
            warnings.append(
                "Claims competitor lacks feature without explicit negative evidence (unobserved pages do not prove absence)."
            )

    if _UNSUPPORTED_FORECAST_RE.search(opp.hypothesis) and opp.experiment.baseline is None:
        confidence = min(confidence, 2)
        warnings.append("Removed weight from unsupported revenue/conversion forecast without baseline.")

    if opp.experiment.estimated_hours > product.available_hours:
        warnings.append(f"Effort ({opp.experiment.estimated_hours}h) exceeds available_hours ({product.available_hours}h).")

    # Deterministic ICE rubric calibration (missing info never yields inflated scores).
    impact = opp.impact
    if not opp.organic_paid_contribution.strip() and "organic" not in opp.hypothesis.lower() and "subscri" not in opp.experiment.primary_metric.lower():
        impact = min(impact, 3)

    ease = opp.ease
    if opp.experiment.estimated_hours > product.available_hours:
        ease = min(ease, 2)
    elif opp.experiment.estimated_hours > 20:
        ease = min(ease, 3)

    # Multi-source high confidence requires independent corroborating sources.
    distinct_ev_count = len(set(opp.evidence_ids) | set(opp.demand_evidence_ids))
    if distinct_ev_count < 2 and confidence > 3:
        confidence = 3
        warnings.append("Fewer than 2 supporting evidence sources caps confidence at 3.")
    elif distinct_ev_count < 3 and confidence > 4:
        confidence = 4
        warnings.append("Confidence=5 requires at least 3 distinct supporting evidence sources.")

    impact_just = opp.impact_justification.strip() or (
        f"Impact {impact}/5: targets '{opp.audience}' via '{opp.channel}' toward '{opp.experiment.primary_metric}'."
    )
    conf_just = opp.confidence_justification.strip() or (
        f"Confidence {confidence}/5: {len(opp.evidence_ids)} observation source(s), "
        f"{len(opp.demand_evidence_ids)} demand source(s){'; ' + '; '.join(dem_notes) if dem_notes else ''}."
    )
    ease_just = opp.ease_justification.strip() or (
        f"Ease {ease}/5: {opp.experiment.estimated_hours}h vs {product.available_hours}h budget, "
        f"{opp.experiment.cash_cost} {opp.experiment.currency} cash."
    )

    weakness_ev = opp.competitor_weakness_evidence.strip() or f"Observed in {', '.join(opp.evidence_ids)}"
    demand_ev_txt = opp.independent_demand_evidence.strip() or (
        f"Grounded in {', '.join(opp.demand_evidence_ids)}" if opp.demand_evidence_ids else "Missing independent demand evidence"
    )
    reach_txt = opp.audience_reachability.strip() or f"{opp.channel} -> {opp.audience}"
    feas_txt = opp.execution_feasibility.strip() or f"{opp.experiment.estimated_hours}h within {product.available_hours}h limit"
    contrib_txt = opp.organic_paid_contribution.strip() or f"Targets {opp.experiment.primary_metric}"

    fit_lower = opp.product_fit.lower()
    needs_fit_check = any(tok in fit_lower for tok in ("unverified", "requires verification", "unknown"))

    if confidence < 3:
        status = "research_queue"
    elif warnings or needs_fit_check:
        status = "needs_review"
    else:
        status = "qualified"

    score = impact * confidence * ease
    elig_reasons: list[str] = []
    if status != "qualified":
        elig_reasons.append(f"Qualification status is '{status}', must be 'qualified' for execution.")
    if not opp.demand_evidence_ids:
        elig_reasons.append("Missing independent customer demand evidence.")
    if confidence < 3:
        elig_reasons.append(f"Confidence ({confidence}) is below execution threshold (3).")
    if needs_fit_check:
        elig_reasons.append("Product fit requires verification before execution.")

    updated = opp.model_copy(
        update={
            "impact": impact,
            "confidence": confidence,
            "ease": ease,
            "impact_justification": impact_just,
            "confidence_justification": conf_just,
            "ease_justification": ease_just,
            "competitor_weakness_evidence": weakness_ev,
            "independent_demand_evidence": demand_ev_txt,
            "audience_reachability": reach_txt,
            "execution_feasibility": feas_txt,
            "organic_paid_contribution": contrib_txt,
            "priority_score": score,
            "status": status,
            "execution_eligible": False,
            "eligibility_reasons": elig_reasons,
            "limitations": list(dict.fromkeys(opp.limitations + warnings)),
        }
    )
    return updated, ValidationResult(opportunity_id=opp.opportunity_id, valid=True, status=status, reasons=warnings)


class InvalidTransitionError(ValueError):
    """Raised when attempting an illegal approval or execution-eligibility transition."""


def check_execution_prerequisites(
    opp: Opportunity,
    registry: EvidenceRegistry | None = None,
) -> list[str]:
    """Return unmet prerequisites preventing an opportunity from being eligible for execution."""
    reasons: list[str] = []
    if opp.status != "qualified":
        reasons.append(f"Opportunity status is '{opp.status}'; only 'qualified' opportunities are execution-eligible.")
    if opp.confidence < 3:
        reasons.append(f"Confidence {opp.confidence} < 3.")
    if not opp.evidence_ids:
        reasons.append("Missing observation evidence_ids.")
    if not opp.demand_evidence_ids:
        reasons.append("Missing customer demand_evidence_ids.")
    if registry is not None:
        missing_obs = [eid for eid in opp.evidence_ids if registry.get(eid) is None]
        missing_dem = [eid for eid in opp.demand_evidence_ids if registry.get(eid) is None]
        if missing_obs or missing_dem:
            reasons.append(f"Unresolved evidence references: {missing_obs + missing_dem}")
    fit_lower = opp.product_fit.lower()
    if any(tok in fit_lower for tok in ("unverified", "requires verification", "unknown")):
        reasons.append("Product fit is unverified.")
    if not opp.experiment.action.strip() or not opp.experiment.tracking_id.strip() or not opp.experiment.primary_metric.strip():
        reasons.append("Experiment action, tracking_id, and primary_metric are required.")
    return reasons


def apply_approval_transition(
    opp: Opportunity,
    target_state: ApprovalState,
    registry: EvidenceRegistry | None = None,
) -> Opportunity:
    """Enforce strict separation between qualification, research approval, and execution eligibility."""
    normalized_target: ApprovalState = "approved_for_execution" if target_state == "approved" else target_state
    if opp.status == "rejected" and normalized_target != "rejected":
        raise InvalidTransitionError("Rejected opportunity cannot be approved.")

    if normalized_target == "approved_for_execution":
        unmet = check_execution_prerequisites(opp, registry=registry)
        if unmet:
            raise InvalidTransitionError("Cannot approve for execution: " + "; ".join(unmet))
        return opp.model_copy(
            update={
                "experiment": opp.experiment.model_copy(update={"approval_state": "approved_for_execution"}),
                "execution_eligible": True,
                "eligibility_reasons": [],
            }
        )

    if normalized_target == "approved_for_research":
        if opp.status == "qualified":
            # Qualified items can still be approved for research if desired, never execution-eligible until execution-approved.
            pass
        return opp.model_copy(
            update={
                "experiment": opp.experiment.model_copy(update={"approval_state": "approved_for_research"}),
                "execution_eligible": False,
                "eligibility_reasons": check_execution_prerequisites(opp, registry=registry)
                or ["Approved for research only; not approved for marketing execution."],
            }
        )

    return opp.model_copy(
        update={
            "experiment": opp.experiment.model_copy(update={"approval_state": normalized_target}),
            "execution_eligible": False,
            "eligibility_reasons": check_execution_prerequisites(opp, registry=registry)
            or [f"Approval state is '{normalized_target}'."],
        }
    )


def rank_opportunities(
    opportunities: list[Opportunity],
) -> tuple[list[Opportunity], list[Opportunity], list[Opportunity]]:
    """Return (active_shortlist, research_queue, rejected) deterministically sorted."""
    active: list[Opportunity] = []
    research: list[Opportunity] = []
    rejected: list[Opportunity] = []

    for opp in opportunities:
        recomputed = opp.model_copy(update={"priority_score": opp.impact * opp.confidence * opp.ease})
        if recomputed.status == "rejected":
            rejected.append(recomputed)
        elif recomputed.status == "research_queue" or recomputed.confidence < 3:
            research.append(recomputed.model_copy(update={"status": "research_queue"}))
        else:
            active.append(recomputed)

    sort_key = lambda o: (-o.priority_score, -o.confidence, o.opportunity_id)
    active.sort(key=sort_key)
    research.sort(key=sort_key)
    rejected.sort(key=sort_key)
    return active, research, rejected


def evaluate_claims(
    cases: list[LabeledClaimCase],
    registry: EvidenceRegistry,
    invented_numeric_count: int = 0,
) -> EvaluationReport:
    """Evaluate claim reference integrity and quote-level support against Section 9 gates."""
    if not cases:
        return EvaluationReport(
            total_claims=0,
            valid_reference_count=0,
            valid_reference_rate=0.0,
            supported_count=0,
            supported_rate=0.0,
            invented_numeric_count=invented_numeric_count,
            passed_gates=False,
            failures=["No labeled claim cases supplied."],
        )

    valid_refs = 0
    supported = 0
    semantic_correct = 0
    unsupported_actual = 0
    failures: list[str] = []
    for case in cases:
        ref_ok, entailment, _, reason = verify_claim_semantics(
            case.claim_text,
            [case.evidence_id],
            case.supporting_quote,
            registry,
            claim_kind=case.claim_kind,
        )
        if ref_ok:
            valid_refs += 1
        is_supported = entailment == "supported"
        if not is_supported:
            unsupported_actual += 1
        if ref_ok and is_supported == case.expected_supported:
            supported += 1
        else:
            failures.append(f"{case.claim_id}: expected_supported={case.expected_supported}, got={entailment} ({reason})")

        if case.expected_entailment is not None:
            if ref_ok and entailment == case.expected_entailment:
                semantic_correct += 1
        elif ref_ok and is_supported == case.expected_supported:
            semantic_correct += 1

    total = len(cases)
    ref_rate = valid_refs / total
    sup_rate = supported / total
    sem_rate = semantic_correct / total
    unsup_rate = unsupported_actual / total
    passed = ref_rate == 1.0 and sem_rate >= 0.9 and invented_numeric_count == 0
    return EvaluationReport(
        total_claims=total,
        valid_reference_count=valid_refs,
        valid_reference_rate=round(ref_rate, 4),
        supported_count=supported,
        supported_rate=round(sup_rate, 4),
        semantic_correct_count=semantic_correct,
        semantic_correct_rate=round(sem_rate, 4),
        unsupported_claim_rate=round(unsup_rate, 4),
        invented_numeric_count=invented_numeric_count,
        passed_gates=passed,
        failures=failures,
    )
