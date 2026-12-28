# Darkstore orders

An order system for a small grocery warehouse (a "darkstore"), built on AWS. A customer places an order, the system reserves the stock, and a robot is assigned to it.

The robots are database records, such as "robot 3, busy, order 118". No real or simulated robot moves. The 500 products are made up.

**Status:** the order system runs on AWS. In tests of up to 80 orders a second, nothing was oversold, lost or given two robots. See [the results](docs/results.md).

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
| The order is saved but never queued | The API doesn't queue it. DynamoDB Streams reports every order that needs a robot, and a failed send is retried for up to 24 hours |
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

## Put it on AWS

You need an AWS account, the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), [AWS SAM](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html), and the test setup above. Sign in with `aws login`, which gives a temporary sign-in, so no access keys are needed.

Build and deploy everything in `template.yaml`:

```bash
sam build && sam deploy
```

Load the products and 20 robots. Run this again at any time to reset them:

```bash
.venv/bin/python scripts/seed.py
```

Place an order:

```bash
.venv/bin/python scripts/order.py place assam-tea=2 baking-paper=1
```

Look it up, using the order ID from the answer:

```bash
.venv/bin/python scripts/order.py show ord-0123456789abcdef
```

### Test it in a rush

This sends 20 orders a second for a minute, then checks that nothing was oversold or lost. It resets the stock and robots first.

```bash
.venv/bin/python scripts/load_test.py --rate 20 --seconds 60
```

### Recover failed orders

If the failed-orders alarm goes off, find the reason in the logs and fix it. Then open the dead-letter queue on the SQS page of the AWS website and choose **Start DLQ redrive**. The orders go back to the normal queue and are tried again.

### Delete it from AWS

```bash
sam delete
```

This removes the tables, with every order in them, and everything else in `template.yaml`. SAM also made a small storage bucket for the code, which it shares between projects. To remove that too, empty the bucket whose name starts with `aws-sam-cli-managed-default` on the S3 page, then delete the `aws-sam-cli-managed-default` stack on the CloudFormation page.

## Where things are

- `template.yaml`: everything AWS creates
- `src/handlers/`: one file per Lambda
- `src/store/`: the code they share. `reservation.py` is the part that stops overselling. `route.py` plans how a robot will drive, and `map.json` is the store's floor.
- `scripts/`: load the products, place or look up orders, test the system in a rush or an outage, and compare routes. `export_map.mjs` makes the map from the 3D store, which is a separate project.
- `docs/`: the plan and the test results
