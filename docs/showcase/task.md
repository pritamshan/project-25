Write a production-ready webhook receiver in Python using FastAPI and SQLite for a payment provider. The provider sends three event types: payment.succeeded, payment.failed and refund.created. Each delivery has a JSON body with an event id, a type, a payment id, an amount in pence and a created_at timestamp, plus the headers X-Signature and X-Timestamp.

Requirements:
1. Verify the HMAC-SHA256 signature of the timestamp and the raw request body with a shared secret, compare it in constant time, and reject deliveries whose timestamp is more than 5 minutes old.
2. Process every event exactly once, even though the provider retries failed deliveries and may deliver the same event twice at the same moment.
3. Events can arrive out of order: a refund that arrives before its payment must not be lost or applied twice.
4. Return the right HTTP status for each case, so the provider retries only when a retry can help.
5. Include pytest tests for a duplicate delivery, two concurrent deliveries of the same event, a refund that arrives before its payment, a bad signature and a stale timestamp.

Give one module and one test file, then explain the key design decisions in a short section at the end.
