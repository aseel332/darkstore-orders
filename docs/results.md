# Test results

Measured on December 27, 2026 against the system running on AWS in Oregon (`us-west-2`), from one computer outside AWS.

**In short:** nothing was oversold, lost or given two robots at any speed. The system handled 40 orders a second for a minute without failing a customer, though an earlier run at that speed failed one. At 80 a second it turned many customers away.

## Rushes

Each rush lasted 60 seconds. "Sold out" customers were told so correctly: half of all customers wanted one of the same 5 products.

| Orders a second | Customers | Orders saved | Sold out | Gave up | Requests turned away | Typical wait | 95% waited less than |
|---|---|---|---|---|---|---|---|
| 10 | 600 | 336 | 264 | 0 | 0 | 0.10 s | 0.16 s |
| 20 | 1,200 | 638 | 562 | 0 | 29 | 0.11 s | 0.29 s |
| 40 | 2,400 | 1,154 | 1,246 | 0 | 14 | 0.10 s | 0.17 s |
| 80 | 4,800 | 1,754 | 2,319 | 727 | 15,814 | 13.00 s | 38.67 s |

"Turned away" means that AWS was too busy to take the request, and the customer's app sent it again. A customer gave up after 8 tries. The wait runs from when the customer wanted to order until their final answer, so it includes every retry.

In the same rushes, all of these were 0:

- items oversold, and products with the wrong stock left
- accepted orders that went missing or never finished
- customers with two orders, although 1 in 10 sent the same order twice at the same moment
- orders given more than one robot

## 200 people, 20 items

200 people ordered the same product at the same moment, and 20 were left. Exactly 20 got one and 180 were told it was sold out. The typical wait was 1.8 seconds, and 95% waited less than 9.2 seconds.

## A broken worker

The Lambda that assigns robots lost one of its settings, as it might after a bad update, while 20 orders arrived.

| Time | What happened |
|---|---|
| 0:02 | The worker breaks |
| 0:06 | All 20 customers have their order. None has a robot. |
| 3:18 | Every order has failed 3 times and is in the dead-letter queue |
| 6:35 | The alarm goes off |
| 6:37 | The worker is fixed and the orders are sent back to the normal queue |
| 6:40 | All 20 orders are finished |

Customers noticed nothing when ordering, and no order was lost. The slow part is the alarm: it went off more than 3 minutes after the last order had failed.

## What limits the speed

- **Lambda.** This AWS account can run 10 Lambdas at once. At 80 orders a second all 10 were busy, and AWS refused 3,695 requests.
- **The API's own limit.** `template.yaml` allows 100 requests a second, to protect the credits. Retries pushed the rush past that, and it refused another 12,119.

The store expects about 130 orders in its busiest hour. 20 orders a second is more than 500 times that, so neither limit needs raising.

## Runs differ

The same rushes were run once before, with the same zeros. At 40 orders a second that run was worse: 643 requests were turned away and one customer gave up. One of the 200 buyers gave up too. So 40 a second is close to the limit, and 20 is safe.

That earlier run is not in the table, because the test then counted a customer who sent an order twice as two people giving up. This was fixed before the final run.

## How it was measured

- `scripts/load_test.py` sends orders on a fixed timetable, even when earlier ones are still waiting. Each customer wants 1 to 6 products.
- **Overselling** is checked by adding up every item in every saved order and comparing it with the stock before and after.
- **Extra robots** are checked by counting the worker's log lines, one for each robot it assigns.
- `tests/test_load_test.py` gives the checks a made-up run with each kind of failure, to prove that they notice it.
- **Robots were pretend.** A script finished each order about 1 second after it got a robot, where a real trip would take minutes. How long orders waited for a robot is therefore left out: it says little about a real store.

To repeat it:

```bash
.venv/bin/python scripts/load_test.py --rate 20 --seconds 60
```

```bash
.venv/bin/python scripts/load_test.py --buyers 200
```

```bash
.venv/bin/python scripts/outage_test.py --orders 20
```
