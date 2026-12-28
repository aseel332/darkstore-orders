# Setting up the AWS account

Checked against AWS's docs on December 27, 2026. Never put passwords, codes, keys or the account ID in this repo or in a chat.

## 1. Sign up

1. Go to [aws.amazon.com](https://aws.amazon.com) and choose **Sign up**.
2. If two versions are offered, pick **Sign up for AWS (advanced)**. It has a root user and lets you choose the region.
3. Enter an email, an account name and a strong password.
4. Choose the **Free** plan, not Paid.
5. Fill in contact, card and phone details. A card is required even on the Free plan.
6. If asked about support, pick the free Basic option.

Activation usually takes minutes but can take up to 24 hours.

## 2. Lock the root user

Root is the owner login that can do anything, so protect it and then stop using it.

1. Account name (top right) → **Security credentials** → **Assign MFA device**.
2. Choose **Passkey or Security Key**, or **Authenticator app**, and finish the steps.

## 3. Set a budget alert (still as root)

1. Search for **Budgets** → **Create budget** → **Use a template (simplified)** → **Zero spend budget**.
2. Enter an email and create it.

## 4. Make an everyday user

1. Search for **IAM** → **Users** → **Create user**.
2. Turn on console access and set a password.
3. **Attach policies directly** → tick only `AdministratorAccess`. It allows everything, including `aws login`, so no other policy is needed. A user can have at most 10 policies by default.
4. Save the user's console sign-in link and add MFA to this user too.
5. Sign out of root and use this user from now on.

## 5. Region

Use **US West (Oregon), `us-west-2`**.

## 6. Sign in from the terminal

`aws login` needs AWS CLI 2.32.0 or newer. It opens the browser and gives the terminal a temporary sign-in that lasts up to 12 hours.

```bash
aws login
```

Do not create access keys. Do not turn on IAM Identity Center or AWS Organizations: creating an organization moves the account to the Paid plan and ends the free credits.

## When the Free plan ends

It ends after 6 months or when the credits run out, whichever comes first. The account then closes. AWS keeps the data for 90 days in case you upgrade.

## Sources

- [Create an AWS account](https://docs.aws.amazon.com/accounts/latest/reference/manage-acct-creating.html)
- [New and advanced sign-up compared](https://docs.aws.amazon.com/accounts/latest/reference/sign-up-for-aws.md)
- [Free plan rules](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html)
- [`aws login`](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html)
- [Enabling Identity Center](https://docs.aws.amazon.com/singlesignon/latest/userguide/enable-identity-center.html)
