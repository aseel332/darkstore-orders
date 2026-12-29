# Test results

- [The order system in a rush](#the-order-system-in-a-rush), measured on AWS
- [Choosing a route](#choosing-a-route), measured on a computer
- [Simulated robots](#simulated-robots), measured on AWS
- [When robots fail](#when-robots-fail), measured on AWS

# The order system in a rush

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
PYTHONPATH=src .venv/bin/python scripts/load_test.py --rate 20 --seconds 60
```

```bash
PYTHONPATH=src .venv/bin/python scripts/load_test.py --buyers 200
```

```bash
PYTHONPATH=src .venv/bin/python scripts/outage_test.py --orders 20
```

# Choosing a route

Measured on December 28, 2026 on a computer, without AWS: 5,000 made-up orders on the 3D store's floor plan.

**In short:** always driving to the nearest shelf next cuts driving by 20.5%. The shortest possible route would save only 1.9 points more.

| Which shelf comes next | Driving per order | Saved |
|---|---|---|
| As the customer listed them | 82.5 m | |
| Nearest shelf next | 65.6 m | 20.5% |
| Shortest possible route | 64.0 m | 22.4% |

- **The robots use "nearest shelf next".** For 59% of orders it was already the shortest route.
- **It isn't always good.** In the worst of the 5,000 orders it drove 21.6 m further than needed.
- **Why not the shortest?** The number of routes explodes. An order of 5 shelves has 120 possible routes, and one of 12 has 479 million. There are smarter methods, such as the one this test uses, but they are harder to understand for a gain of 1.6 m.
- **Planning is fast.** One route took 5.9 ms, and 95% took less than 10.3 ms. This was not measured on Lambda, which will be slower.
- **Every shelf spot can be reached** from the packing area: all 1,907 of them, which covers all 500 products.

## How it was measured

- Orders have 4.7 different products on average, a figure from the 3D store's research. Popular products are ordered more often, but how well each one sells is made up.
- Every drive starts and ends at the packing area. Robots move in four directions on squares of 20 cm, and other robots are not in the way.
- The tests compare "shortest possible" with trying every route, for orders of up to 6 shelves.

To repeat it, which takes about half a minute:

```bash
PYTHONPATH=src .venv/bin/python scripts/compare_routes.py --orders 5000
```

# Simulated robots

Measured on December 29, 2026 on AWS, with 5 simulated robots connected from one computer.

**In short:** orders go from `PLACED` to `COMPLETED` without help, and a trip takes as long as the map says it should.

## Three orders at walking speed

| Products | Driving | Expected trip | Measured trip | Placed to completed |
|---|---|---|---|---|
| 1 | 26.4 m | 54.4 s | 54.9 s | 57.3 s |
| 2 | 50.4 m | 86.4 s | 87.3 s | 89.8 s |
| 5 | 50.8 m | 110.8 s | 111.8 s | 112.4 s |

- The expected trip is 1 metre a second, plus 8 seconds for each product and 20 seconds at packing. Those three numbers are assumptions.
- The robot had its job at most 1.0 second after it was assigned.
- Three orders show that it works. They are too few to say how long an average order takes. Step 7 of the plan measures that.

## The rush again

Robot messages now use the same 10 Lambdas as customers, so the rush was repeated. Pretend robots sent real events through IoT Core, but skipped the driving.

| Test | Orders saved | Gave up | Requests turned away | 95% of customers waited less than |
|---|---|---|---|---|
| 20 orders a second for a minute | 633 | 0 | 0 | 0.13 s |
| 40 orders a second for a minute | 1,156 | 0 | 9 | 0.13 s |
| 200 people, 20 items | 20 | 0 | 744 | 9.89 s |

Again, nothing was oversold or lost, and no order had two robots. The broken worker was tested again too, and all 20 orders were recovered. Over all these tests AWS handled 2,029 robot events with no failures.

# When robots fail

Measured on December 29, 2026 on AWS. In each test 10 robots, each its own program, failed at a random moment in the middle of an order, and 10 others were ready to take over. Each test ran twice, so there are 20 failures of each kind.

**In short:** all 60 orders were completed by a second trip. Nothing that a failed robot said later changed an order.

| What went wrong | Until another robot was picking the order | Middle of each test |
|---|---|---|
| The program was killed | 0.7 to 1.7 s | 0.9 and 1.1 s |
| The program restarted and forgot its order | 1.2 to 2.1 s | 1.6 and 1.7 s |
| The robot was stuck, but its connection stayed open | 32 to 87 s | 56 and 80 s |

- **Why is a stuck robot so much slower?** Its connection looks healthy, so only silence gives it away. The watchdog waits for 30 seconds of silence and looks once a minute, which adds up to about 90 seconds at worst.
- **A killed program is the easy case.** The computer closes its connection at once, so AWS knows immediately. A robot that loses its power or Wi-Fi just goes silent. That was not tested, and will take longer.
- **Back from the dead:** the 20 stuck robots woke up after another robot had their order. They finished their old trip and said "delivered". All 20 messages were refused, and the robots were then free for new orders.
- **Late goodbyes:** the 20 restarted programs were frozen first, so AWS noticed their old connections breaking only after the new ones were working. All 20 goodbyes were ignored, and no new robot was switched off.

## An outage nobody planned

During one test the computer that ran all the robots restarted. Every robot was gone at once.

- AWS took back all 10 orders within the same second.
- They waited for a robot, then moved to the dead-letter queue and set off the alarm.
- Two hours later, new robots were started and the orders were sent back to the normal queue. All 10 were completed 22 seconds after that.

**It also uncovered a bug.** Orders should have waited 10 minutes for a robot, but gave up after 3. The logs showed no error. The queue's own numbers did: it had handed out the messages, but the Lambda was never called. AWS stops a Lambda that triggers itself about 16 times in a row, and an order that waits for a robot goes round in just that way. Now each wait is longer than the last, which fits 10 minutes into 13 rounds.

To check the fix, 3 orders were placed with no robots at all. Robots were started after 8 minutes, and all 3 orders were completed. They noticed the new robots after about 2 minutes, because their waits had become that long.

## The rush again

The Lambda that handles robot events now does more work, so the rush was repeated.

| Orders a second, for a minute | Orders saved | Gave up | Requests turned away | 95% of customers waited less than |
|---|---|---|---|---|
| 20 | 647 | 0 | 0 | 0.17 s |
| 40 | 1,156 | 0 | 2 | 0.17 s |

Nothing was oversold or lost, and no order had two robots.

## Who watches the watchdog?

If the watchdog stops, stuck robots go unnoticed, so it has an alarm of its own. The first test of that alarm failed: the watchdog was stopped for 7 minutes, and the alarm stayed quiet. When numbers stop coming, CloudWatch goes by older ones for a while. Now a missing minute counts as 0. In the repeat test the alarm went off 4 minutes after the watchdog was stopped, and ended 2 minutes after it was back.

To repeat the tests, use `crash`, `restart` or `stuck`. They take 1 to 5 minutes:

```bash
PYTHONPATH=src .venv/bin/python scripts/recovery_test.py crash
```
