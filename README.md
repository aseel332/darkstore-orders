# Darkstore orders

An order system for a small grocery warehouse (a "darkstore"), built on AWS. A customer places an order, the system reserves the stock, and a robot is assigned to it.

The robots are database records, such as "robot 3, busy, order 118". No real or simulated robot moves. The 500 products are made up.

**Status:** built and tested on a computer. Not deployed to AWS yet.

**Next:** it is growing into a control system for a store full of simulated robots. See [the plan](docs/plan.md).

## How an order moves

```mermaid
flowchart LR
    customer([Customer]) -->|POST /orders| api[API Gateway]
    api --> place[Place order<br/>Lambda]
    place -->|take stock and save order<br/>in one transaction| db[(DynamoDB)]
    db -->|stream of new orders| publish[Publish order<br/>Lambda]
    publish --> queue[[SQS queue]]
    queue --> assign[Assign robot<br/>Lambda]
    assign -->|one robot, one order| db
    queue -.->|failed 3 times| dead[[Dead-letter queue]]
    customer -->|GET /orders/id| api
```

| Request | What it does |
|---|---|
| `POST /orders` | Places an order. Needs an `Idempotency-Key` header. |
| `GET /orders/{id}` | Shows the order: `PLACED`, `ASSIGNED` or `COMPLETED` |
| `POST /orders/{id}/complete` | Marks the order done and frees its robot |

## What could go wrong, and what stops it

| Problem | What stops it |
|---|---|
| Two people buy the last item | DynamoDB takes the stock only if there is enough, in one step |
| One item in an order is sold out | The whole order is one transaction, so nothing else is taken |
| The same order is sent twice | The key becomes the order ID, and an ID can be saved only once |
| The order is saved but never queued | The API doesn't queue it. DynamoDB Streams reports every saved order, and a failed send is retried for up to 24 hours |
| SQS delivers a message twice | A robot is assigned only if the order is still `PLACED` |
| Two workers pick the same robot | A robot is taken only if it is still `IDLE` |
| Every robot is busy | The order goes back in the queue for 10 seconds, up to 60 times |
| A message keeps failing | After 3 tries it moves to the dead-letter queue and an alarm goes off |

## Choices worth knowing

- **Why a queue?** Customers get an answer as soon as their stock is reserved. In a rush, orders wait in the queue for a robot instead of failing.
- **Why not queue the order first and take the stock later?** That is safe only with one worker, which is slow, because two workers could still sell the same last item. The customer would also have to wait to hear that something is sold out.
- **Why Streams instead of sending to SQS from the API?** Saving and sending are two steps. A crash between them would leave a saved order that nobody picks. Now there is only one step to get right.
- **Who can call the API?** Only someone signed in to this AWS account. A real shop would use customer logins.
- **Permissions:** each Lambda can use only the tables and queues it needs. For example, the one that reads an order cannot change it.

## Run the tests

```bash
python3.13 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/pytest
```

The tests use fake AWS services on your computer, so they are free and need no account.

## Where things are

- `template.yaml`: everything AWS creates
- `src/handlers/`: one file per Lambda
- `src/store/`: the code they share. `reservation.py` is the part that stops overselling.
- `scripts/seed.py`: loads the products and robots
