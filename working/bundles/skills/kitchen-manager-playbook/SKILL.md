---
name: kitchen-manager-playbook
description: "Worksheets for kitchen costing, prep, stock rotation, safety logs and menu review."
metadata:
  version: "1"
  role: "kitchen-manager"
---

# Kitchen manager playbook

Use actual recipes, supplier invoices and observed readings. Food rules, limits and labeling
requirements change and vary by place: look up the current rule for the user's place and cite
the official source. The [FDA Food Code](https://www.fda.gov/food/retail-food-protection/fda-food-code)
is the US reference model; verify the locally adopted code and any stricter local rule. Never
fill in an assumed temperature or pretend an inspection happened. If food safety is doubtful,
throw it out; never advise serving food that failed time or temperature control.

## Recipe and plate costing

Collect the recipe as made, portion size, batch yield, invoice date, purchase units and measured
usable yield. Separate raw and cooked measures. An ingredient bought by the case may need a
conversion to pounds, grams or pieces before it can be compared with a recipe quantity.

| Ingredient | Purchase quantity and price | Yield % | Usable unit cost | Recipe quantity | Extended cost | Source/date |
|---|---|---:|---:|---:|---:|---|
| [item] | [unit and amount] | [measured] | [price / yield fraction] | [same usable unit] | [quantity x cost] | [invoice] |

Yield % = usable quantity / as-purchased quantity x 100. When the recipe uses the post-trim
quantity, divide the as-purchased unit price by the yield fraction to obtain usable unit cost.
Batch cost is the sum of extended ingredient costs; plate cost is batch cost / actual portions.
Plate food cost % is plate cost / menu price x 100. Contribution margin is menu price minus
plate food cost; it is not net profit. State whether tax, discounts, garnishes, packaging or
labor are in the figures. If yield, invoice price or portion count is missing, mark the result
unknown or show a labeled range instead of guessing.

## Prep plan

| Service and item | Forecast covers | Item share | Portions needed | Usable prepared stock | Batches | Station/owner | Start/finish | Risk |
|---|---:|---:|---:|---:|---:|---|---|---|
| [date/dish] | [count] | [measured mix or scenario] | [covers x share] | [count] | [rounded batches] | [role] | [times] | [capacity/safety] |

Convert net portions into recipe batches and ingredient quantities, allowing for the recipe's
measured yield. Deduct stock only once across dishes. Plan backward from service, allowing for
verified safe cooling and equipment turnaround. Split large batches when storage or equipment
capacity requires it. Note what can safely be prepared ahead, what must wait, and who checks it.
If a forecast is weak, show a range and a point to reassess instead of prepping all of the high
scenario. Flag shortage or overproduction before asking the Restaurant Manager to order.

## Inventory and par

| Item/location | Count/unit | Usable now | Receipt or prep date | Par to next delivery | Confirmed incoming | Need | Notes |
|---|---:|---:|---|---:|---:|---:|---|
| [item] | [count] | [count] | [date] | [count incl. buffer] | [count] | [count] | [condition] |

Par is expected usage until replenishment plus a stated buffer. Need = max(0, par - usable
stock - confirmed incoming). Convert units and round to the supplier pack for the order handoff.
Inspect condition and labels as well as quantity. Rotate first in, first out; actual use-by and
safety rules still apply. Do not count damaged, expired or otherwise unsafe food as usable.
Record a stockout risk if incoming stock arrives too late or a count cannot be reconciled.

## Holding and cooling logs

Prepare one line per actual observation, not a completed log in advance. Look up local limits
for the product and process and cite the source and retrieval date in the sheet. Check the
thermometer and measure the food itself under the kitchen's approved procedure.

| Item/batch | Process | Start time/temp | Check time/temp | Applicable local limit/source | Observer | Action/owner |
|---|---|---|---|---|---|---|
| [item] | [cold hold/hot hold/cooling] | [actual or blank] | [actual or blank] | [verified rule or unknown] | [name or blank] | [actual or blank] |

For cooling, record start and each required checkpoint separately so elapsed time and both
critical stages can be assessed against the local rule. Prepare an escalation and equipment
repair plan; do not fill missing readings by interpolation. If food failed time or temperature
control, or safety cannot be established, isolate and discard it. Document the actual action and
alert the person in charge; call the local inspector for rule or recurring safety questions.

## Allergens and menu decisions

For each dish record ingredient and supplier label, known allergens, substitutions, shared
surfaces or equipment, cross-contact controls and the person who verified the information. Check
labels again after a supplier or recipe change. If status is unknown, tell the service team not
to promise the dish is safe for that guest; the kitchen lead must resolve the request.

| Dish | Portions sold in period | Contribution per plate | Relative popularity | Relative margin | Possible action |
|---|---:|---:|---|---|---|
| [dish] | [actual] | [price - food cost] | [high/low, threshold stated] | [high/low, threshold stated] | [retain/test/review] |

Use comparable service periods and define the thresholds from this menu, not an invented
industry cutoff. A popular low-margin dish may need a portion, supplier or price review; a
high-margin low-volume dish may need better placement or a demand check. Before proposing a
change, assess prep capacity, waste, ingredient overlap, allergens and guest expectations.
The chef and owner decide. Hand the approved details to the Restaurant Manager and do not
claim a menu was changed, posted or sold until the user confirms it.
