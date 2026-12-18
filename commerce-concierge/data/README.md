# Test data · Commerce Concierge

| File | Contents | Used by |
|---|---|---|
| `catalog.json` | 12 products in 4 categories, per-size stock (some sizes at 0), one final-sale item | search, cart, watch, evals c01–c07 |
| `orders.json` | 2 customers, 6 orders: delivered in-window, delivered 68 days ago, final-sale, over $150, shipped, other customer's | order and return cases c08–c13 |
| `returns-policy.md` | 30-day window, final sale, $150 auto-approve limit | returns agent |
| `routing_labels.jsonl` | 24 labelled shopper messages: 16 clear, 6 ambiguous, 2 out of scope (gold route `unclear`) | decision-cascade sweep and gate, `tests/test_cascade.py` |
| `../evals/conversations.yaml` | 15 multi-turn cases incl. 5 policy cases | eval gate |

Edge cases deliberately in the data: SH-RUN-01 out of stock in size 10; BG-RUN-01 out of stock
(for back-in-stock alerts); JK-WIND-01 final sale (order A-5003); A-5002 outside the return window
on 2026-11-08; A-5005 above the auto-refund limit; B-7001 belongs to another customer.
`tests/test_data.py` verifies each edge case is still present so the evals keep testing what they claim.

In `routing_labels.jsonl`, r17 is deliberately one the small model gets wrong with high confidence, and
every order id it mentions exists in `orders.json` (checked by `tests/test_data.py`).
