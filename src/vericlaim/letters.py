"""Render plain-text draft letters from saved demo decisions."""

from jinja2 import Template


LETTER = Template("""Draft claim letter — {{ claim_id }}

{% if decision == "covered" and payout is not none -%}
The available evidence supports coverage for this incident. The eligible amount after the applicable deductible is EUR {{ payout }}.
{% elif decision == "not_covered" -%}
The available evidence supports a coverage exclusion for this incident.
{% else -%}
Your claim requires further review before a coverage or payment decision can be issued.
{% endif -%}
{% if clauses %}
Policy references: {{ clauses | join(", ") }}.
{% endif -%}
""")


def render_draft(decision: dict) -> str:
    payout_cents = decision["eligible_amount_cents"]
    payout = None
    if payout_cents is not None:
        euros, cents = divmod(payout_cents, 100)
        payout = f"{euros:,}.{cents:02d}"
    return LETTER.render(
        claim_id=decision["claim_id"],
        decision=decision["decision"],
        payout=payout,
        clauses=[citation for citation in decision["citations"] if citation.startswith("C-")],
    ).strip()
