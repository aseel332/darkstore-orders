# Plan: a control system for darkstore robots

Written December 27, 2026. Target for steps 1 to 7: December 30, 2026.

## What this is

A darkstore is a small warehouse that packs grocery orders in minutes. This system takes an order, reserves its stock, gives it to a robot, follows the robot around the store, and hands the order to another robot if the first one fails.

The robots are simulated: each one is a small program that behaves like a robot and talks to AWS the way a real one could. The products are made up. The store map comes from [digital-twin](https://github.com/aseel332/digital-twin), a 3D model of a darkstore.

**Three promises, checked by tests and by breaking things on purpose:**

1. The last item is never sold twice.
2. An accepted order is never lost, even if a robot or a server fails.
3. Only one robot's work ever counts for an order, even if two robots believe it is theirs.

## Where it stands

| Part | State |
|---|---|
| Take an order, reserve stock, queue it, mark a robot as busy | Running on AWS (step 1), and [tested in a rush](results.md) (step 2) |
| Store map and routes | Built and [measured](results.md#choosing-a-route) (step 3) |
| Simulated robots that take jobs and drive them | Running on AWS (step 4) |
| Recovery when a robot fails | Running on AWS, and [measured](results.md#when-robots-fail) (step 5) |
| Operator view | Not yet |

## How it will work

```mermaid
flowchart LR
    customer([Customer]) -->|order| api[API Gateway]
    api --> place[Place order]
    place -->|reserve stock and save| db[(DynamoDB)]
    db -->|order was placed| queue[[SQS queue]]
    queue --> assign[Assign robot<br/>and plan route]
    assign --> db
    db -->|robot was assigned| job[Send job]
    job --> iot{{IoT Core}}
    iot <-->|jobs, positions, events| robots([Simulated robots])
    iot -->|positions| db
    iot -->|events| progress[Update order]
    progress --> db
    watchdog[Watchdog<br/>every minute] -->|free orders from<br/>silent robots| db
    operator([Operator]) --> api
```

**IoT Core** is Amazon's message service for connected devices. Robots stay connected to it, so the cloud can reach them at any moment and notices when they disappear.

### The life of an order

```mermaid
stateDiagram-v2
    [*] --> PLACED: stock reserved
    PLACED --> ASSIGNED: robot chosen
    ASSIGNED --> PICKING: robot accepts
    PICKING --> COMPLETED: crate reaches packing
    ASSIGNED --> PLACED: robot failed
    PICKING --> PLACED: robot failed
```

Whenever an order becomes `PLACED`, DynamoDB Streams puts it in the queue. A new order and a rescued order therefore take exactly the same path, and there is only one path to get right.

### Messages

| Topic | Direction | When | Content |
|---|---|---|---|
| `store/1/robots/{id}/jobs` | cloud to robot | an order is assigned | order, trip number, stops in order |
| `store/1/robots/{id}/events` | robot to cloud | online, accepted, delivered, offline, and lost (sent by AWS) | session, order, trip number |
| `store/1/robots/{id}/position` | robot to cloud | every second while it works | x, y, what it is doing, order, trip number |

Positions go straight from IoT Core into DynamoDB without a Lambda. Twenty robots send 20 messages a second, and this account can run only 10 Lambdas at once.

## What can go wrong

| Problem | What stops it |
|---|---|
| Two people buy the last item | Stock is checked and taken in one step (built) |
| The same order is sent twice | Its key becomes the order ID, which can be saved only once (built) |
| The system crashes after saving an order | The database stream queues it, not the API (built) |
| SQS delivers an order twice | A robot is assigned only if the order is still `PLACED` (built) |
| A robot is assigned but never hears about it | The job is also sent from the stream. If the robot doesn't accept in 30 seconds, the order goes to another one. |
| A robot program crashes | IoT Core sends the robot's "last will", a goodbye message it left when it connected |
| A robot goes silent without disconnecting | The watchdog looks for busy robots with no position for 30 seconds |
| A robot thought to be dead comes back and says "delivered" | Every assignment has a new **trip number**. Messages from an old trip are refused. |
| A robot reconnects, and its old goodbye arrives late | Every connection has a **session ID**. A goodbye from an old session is ignored. |
| A robot event keeps failing | After 3 tries it goes to the dead-letter queue and an alarm goes off |

A killed program is noticed within a second. The watchdog runs once a minute, so a silent robot can take up to about 90 seconds to notice. Both are [measured](results.md#when-robots-fail).

## What was tested before planning

About 2,600 simulated orders on the store's real floor plan, at 130 orders an hour with 8 robots:

| Rule | Driving per order | Order placed to packed |
|---|---|---|
| Any free robot, shelves in the order they were listed | 74.7 m | 2.3 min |
| Closest free robot, shelves as listed | 74.7 m | 2.3 min |
| Go to the nearest shelf next | 58.6 m | 2.0 min |
| Try every possible route and take the shortest | 57.5 m | 1.9 min |

- **Choosing the closest robot saves nothing.** Every robot finishes at the packing area, so free robots are all in the same place. The system will take any free robot.
- **The route matters.** Always going to the nearest shelf next cuts driving by 22%, and trying every route adds only 1 or 2 points more.
- **Six robots are enough** for the busiest hour, at about 2.1 minutes per order.
- **Every shelf can be reached** from the packing area.

These come from a quick trial. Step 3 repeated the route rules with the project's own code, so quote [those results](results.md#choosing-a-route) instead. Its distances are longer because its robots cannot cut corners diagonally.

## Steps

Each step is one pull request. After each one, `main` works and could be the final version.

### 1. Put the order system on AWS

- Deploy what is already built.
- Let the stream queue any order that becomes `PLACED`, not only new ones. This has to be set before the first deployment, because a stream's type can't be edited later.
- Add a command to place an order and read it back.
- Write down how to deploy and how to delete everything.

**Done when** a real order on AWS goes from `PLACED` to `ASSIGNED`.

### 2. Test the order system in a rush

- Send far more than 130 orders an hour, with many people wanting the same few items.
- Record orders sent, failures, oversold items, duplicate assignments and response times.
- Break it on purpose: send one order twice, let two people buy the last item, and stop the worker, then recover the failed orders.

**Done when** `docs/results.md` holds real numbers and says how they were measured. Oversold items and duplicate assignments must both be 0.

### 3. Give orders a map and a route

- Export shelf positions and walkable floor from the 3D store into one map file.
- Plan a short route: start, shelves, packing area.
- Compare the route rules over thousands of orders.

**Done when** every product can be reached, and the driving saved is measured and written down. This step uses no AWS.

### 4. Connect simulated robots

- Add IoT Core, the three message topics, and the Lambdas that send jobs and handle events.
- Write the robot program. It connects, waits for a job, drives the route at walking speed, and reports its position.
- Remove the `complete` request, because robots now report this themselves.

**Done when** an order goes from `PLACED` to `COMPLETED` with no human help.

### 5. Recover when a robot fails

- Add the last will, the watchdog, trip numbers and session IDs.
- Kill a robot program halfway through an order. Then bring one back from the dead and let it claim an order that is no longer its own.

**Done when** another robot finishes the order, the old robot's messages are refused, and the recovery time is measured.

### 6. Show the operator what is happening

- Add a request that returns every robot, its position and its order.
- Add a CloudWatch dashboard: orders, waiting time, busy robots and failures.
- Add an alarm for orders that take too long.

**Done when** an operator can spot a failed robot and a growing queue without reading logs.

### 7. Run a full rush and write it up

- Run the whole system in a rush while killing robots.
- Finish `docs/results.md` and the README.

**Done when** no accepted order is lost, and every number in the README comes from a recorded run.

### Extras, in this order

8. **Live map.** A web page that draws the store and its robots, plus a replay of a recorded rush that anyone can open without touching the AWS account.
9. **Deploy from GitHub.** Merging to `main` deploys by itself, using a temporary sign-in instead of stored AWS keys.
10. **History.** Keep every position in S3 and answer questions with SQL, such as which aisle is the busiest.

## Dates, and what to cut

| Day | Steps |
|---|---|
| December 28 | 1, 2 and 3 |
| December 29 | 4 and 5 |
| December 30 | 6 and 7 |
| Later | 8, 9 and 10 |

If time runs short, cut in this order: extras, then step 6, then the size of the rush in step 7. Steps 1, 2, 4 and 5 matter most, because they prove the three promises. Step 4 needs the map from step 3, but not the comparison of routes.

## Cost and limits

| | |
|---|---|
| Twenty robots driving for an hour | about $0.14 of credit |
| 10,000 orders | about $0.25 of credit |
| Sitting idle | about $0 (the watchdog uses a cent or two a month) |
| Expected total | under $5 of the $100 credit |

- New resources are listed, with their cost, before each deployment.
- The account can run 10 Lambdas at once. Step 2 showed that this is enough: 20 orders a second worked, and the busiest hour needs about 130 orders in total.
- Robots run only during tests. A forgotten robot would keep sending messages, so the robot program stops by itself after a set time.

## Assumptions, and what is left out

- **Assumed:** robots drive 1 metre a second, spend 8 seconds per product and 20 seconds at packing. The 130 orders in the busiest hour is also an assumption, from the 3D store's research.
- **Picking is only a delay.** Taking a product off a shelf is hard for real robots and is not simulated.
- **Robots pass through each other.** Traffic and collisions are not handled.
- **A failed robot still holds what it picked.** The system gives the order to another robot, but a person would have to collect the first crate.
- **One sign-in for all robots.** The simulated robots use the developer's temporary AWS sign-in. Real robots would each have their own certificate, limited to their own topics.
- **No customers or payments.** The API accepts only callers signed in to the AWS account.

## Later: the 3D store

The 3D store could listen to the same position messages and show the robots moving through its aisles. Both projects already share shelf codes and floor positions, so nothing here needs to change for that.
