# Scalability Design







How SACCO MIS scales from a pilot with a few tenants to thousands of



tenants across the region, without a rewrite.







For tenancy mechanics see `docs/07\_multi\_tenancy.md`. For the schema



see `docs/06\_data\_model.md`. For architecture decisions see the ADRs.







---







## 1. Growth targets







The design targets three horizons:







| Horizon | Tenants | Members | Transactions/day | Requests/s (peak) |



|---|---|---|---|---|



| \*\*H1 — Pilot\*\* | 5–20 | 50,000 | 50,000 | 20 |



| \*\*H2 — Growth\*\* | 200–500 | 500,000 | 1,000,000 | 200 |



| \*\*H3 — Regional\*\* | 2,000+ | 5,000,000 | 20,000,000 | 2,000 |







Every decision below is meant to hold through H2 without redesign,



and to have a clear path to H3.







---







## 2. Architectural principles







1\. \*\*Stateless web tier.\*\* No session or user state in the app



&#x20;  process. Sessions live in Redis; the DB holds everything else.



2\. \*\*Async for slow work.\*\* PDFs, SMS, reconciliation, interest



&#x20;  accrual, reports — all off the request path via Celery.



3\. \*\*Read/write split.\*\* Writes go to the primary. Read-heavy



&#x20;  endpoints can route to a replica.



4\. \*\*Partition the hot tables.\*\* Anything that grows without bound



&#x20;  gets monthly partitions.



5\. \*\*Namespace all shared resources by tenant.\*\* Redis keys, rate



&#x20;  limits, cost tracking.



6\. \*\*Cache with namespaces and short TTLs.\*\* No cross-tenant cache



&#x20;  bleed.



7\. \*\*Backpressure at the edge.\*\* Cloudflare + Nginx + application



&#x20;  rate limits, three layers.







Every later section is a concrete instance of one of these.







---







## 3. Web tier







### 3.1 Pods







- \*\*Gunicorn\*\* with `gthread` worker class.



- Default: `workers = 4 \* cpu + 1`, `threads = 4`. Tuned per pod



&#x20; type (web vs API) at deployment.



- `max\_requests = 2000` with jitter, to recycle workers and limit



&#x20; memory creep.



- Pods are stateless; any pod can serve any request.







### 3.2 Horizontal scaling







Kubernetes HPA scales on:







- \*\*CPU\*\* — target 65% utilization.



- \*\*Memory\*\* — target 75% utilization.







Scale-up aggressive (30s stabilization), scale-down conservative



(300s). Minimum 3 replicas for availability across zones.







At H2, expected web pods at peak: 6–12. At H3: 20–40.







### 3.3 Sessions







- All session state in Redis (see ADR-0008).



- Redis in HA mode (ElastiCache Multi-AZ, or Sentinel).



- Sessions are namespaced `t:<tenant\_id>:sess:<id>` for scoped



&#x20; cleanup.







### 3.4 Static assets







- Served by the ingress/Nginx, not by Flask.



- Cached with content hashes and long `Cache-Control`.



- Global CDN via Cloudflare at H2+.







---







## 4. Database







PostgreSQL 17. The primary scales vertically; reads scale



horizontally with replicas.







### 4.1 Primary







- Single primary for writes.



- Instance size grows with load (H1: `db.t4g.medium`; H3: `db.r6g.4xlarge`).



- Multi-AZ automatic failover.



- Encrypted storage with KMS.



- Automated backups + PITR (35 days).







### 4.2 Read replicas







- Two replicas at H1; 3–4 at H2; shard-aware at H3.



- Used for:



&#x20; - Reports and dashboards.



&#x20; - Search on member names (fuzzy, expensive).



&#x20; - Bulk exports.



&#x20; - Nightly accrual reads (to avoid contention on the primary).



- Replication lag alarm at > 30 seconds.



- \*\*Read-your-own-writes\*\*: after a write, that user's next read



&#x20; is forced to the primary for a short window (session flag).







### 4.3 Connection pooling







- \*\*PgBouncer\*\* in transaction mode between the app and Postgres.



- `max\_client\_conn = 5000`, `default\_pool\_size = 25`,



&#x20; `reserve\_pool\_size = 10`.



- This lets 30 web pods share \~100 Postgres connections.







### 4.4 Partitioning







Tables that grow without bound are partitioned by month:







| Table | Partition key | Retention |



|---|---|---|



| `savings\_transactions` | `posted\_at` | 7 years hot, then S3 |



| `journal\_lines` | `created\_at` | 7 years |



| `audit\_log` | `created\_at` | 5 years |



| `loan\_repayments` | `posted\_at` | 7 years |



| `sms\_log` | `created\_at` | 2 years |







- A Celery Beat task creates the next 3 months ahead of time.



- An archival task (Phase 9) moves old partitions to S3 as Parquet



&#x20; and detaches them.



- Queries that filter by date range benefit from partition pruning.







### 4.5 Per-tenant isolation at scale







Two thresholds trigger tenant sharding:







1\. \*\*Storage\*\*: a single tenant exceeds \~20% of the database size.



2\. \*\*Load\*\*: a single tenant exceeds \~30% of primary CPU.







When either is crossed, that tenant's data moves to a dedicated



database on a dedicated instance. The application code stays the



same; only the connection URL resolver changes:







```



tenant -> database URL



default -> pgbouncer://primary/sacco



big-tenant -> pgbouncer://dedicated/tenant\_x



```







Sharding is expected no earlier than H3.







### 4.6 Query discipline







- No unbounded `SELECT \*` on transactional tables.



- Every list view is paginated.



- Every report has a date range.



- Every expensive query has a `statement\_timeout` (30s global, 5s



&#x20; for user-facing).



- `EXPLAIN ANALYZE` before merging any query touching a partitioned



&#x20; table.







---







## 5. Caching







Redis 7. Sessions, rate limits, and a short-TTL cache for hot reads.







### 5.1 Namespacing







All tenant-scoped keys are prefixed `t:<tenant\_id>:`. The



`NamespacedRedis` wrapper in `app/redis\_client.py` enforces this.







### 5.2 What to cache







| Cache | TTL | Invalidation |



|---|---|---|



| Dashboard KPIs | 60 s | On transaction in that tenant |



| Member lookup by ID | 5 min | On member update |



| Role → permission matrix | 1 h | On role change |



| Tenant config | 10 min | On admin update |



| Feature flags | 1 min | On change |







### 5.3 What not to cache







- Any balance, ledger, or GL value.



- Any security-sensitive decision (permissions checked per request).



- Anything that must be strongly consistent.







### 5.4 Cache-aside pattern







Services read from Redis; on miss, read from DB and populate. Invalidation



is write-through (delete the key on write). We do not use



write-back caching for financial data.







### 5.5 Redis capacity







- H1: single node, 1 GiB.



- H2: HA cluster, 4 GiB.



- H3: cluster mode, 16+ GiB, session and cache on separate



&#x20; databases or clusters.







---







## 6. Asynchronous work







Celery 5 with Redis as broker and result backend.







### 6.1 Queues







Separate queues per workload class, so one slow job can't starve



another:







| Queue | Purpose | Scale profile |



|---|---|---|



| `payments` | Provider callbacks, reconciliation | Bursty, latency-sensitive |



| `reports` | PDF/XLSX generation | Heavy CPU, throughput matters |



| `notify` | SMS, email | Steady, high volume |



| `batch` | Interest accrual, penalties, reminders, partitions, retention | Scheduled, long-running |



| `default` | Everything else | Low |







Workers are separate deployments, scaled independently:







- `payments`: 2–4 pods.



- `reports`: 2 pods (CPU heavy).



- `notify`: 2 pods.



- `batch`: 1–2 pods (cron-driven).



- `default`: 1–2 pods.







### 6.2 Beat







Single Celery Beat instance, protected by a Redis lock (only one



leader runs the schedule at a time). At H3, migrate to a



Kubernetes CronJob per schedule for better isolation.







### 6.3 Retry and dead-letter







- Tasks are idempotent and safe to retry.



- Retries with exponential backoff (max 5 attempts, cap 1 hour).



- Failed tasks land in a `dead\_letter` Redis list; alerting fires



&#x20; on any dead-letter entry.







### 6.4 Rate-limited outbound







Outbound work (SMS, MoMo disbursements) is throttled per provider



to respect provider SLAs and avoid penalties.







---







## 7. Multi-tenant fairness







### 7.1 Noisy neighbor mitigation







| Concern | Control |



|---|---|



| CPU | Per-tenant rate limits + connection pool caps |



| DB | `statement\_timeout`, PgBouncer pool per service |



| Redis | Namespaced keys, per-tenant memory alarm |



| Queue | High-volume tenants get their own Celery queue at H3 |



| SMS | Per-tenant monthly quota, enforced in `notify` queue |







### 7.2 Per-tenant cost tracking







Every operation records its cost against the tenant:







- DB rows written.



- SMS sent.



- MoMo transactions.



- Storage used.







A nightly job aggregates into `tenant\_usage\_metrics`. Billing at H2+



uses this table.







### 7.3 Fair scheduling







Celery at H3 uses per-tenant routing for the `batch` queue so one



tenant's nightly accrual doesn't delay another's.







---







## 8. Edge and network







### 8.1 Cloudflare







- TLS termination, HSTS preload.



- WAF rules for common attack patterns (SQLi, XSS, LFI).



- Bot management.



- DDoS absorption.



- Geo-blocking for regions where we don't operate (configurable).







### 8.2 Ingress







- Nginx at the edge of the cluster.



- L7 rate limiting as a coarse second layer.



- HTTP/2.



- Request/response compression.



- Timeouts aligned with application-side timeouts.







### 8.3 Application rate limits







Three-way limiter (`Flask-Limiter` with Redis):







- Per IP.



- Per user.



- Per tenant.







Specific endpoints override the defaults. See `docs/08\_security.md` §7.6.







---







## 9. Availability







### 9.1 SLOs







| Metric | MVP | GA + 6 months |



|---|---|---|



| Availability | 99.5% | 99.9% |



| p95 UI latency | < 500 ms | < 400 ms |



| p95 API latency | < 300 ms | < 200 ms |



| MoMo callback processing | < 5 s | < 2 s |



| RPO | ≤ 5 min | ≤ 5 min |



| RTO | ≤ 30 min | ≤ 15 min |







Error budget policy:







- 99.5% monthly = 3h 39m downtime budget.



- When 50% consumed, feature work pauses; reliability takes priority.







### 9.2 Multi-AZ







- All infrastructure spans 3 availability zones.



- Postgres Multi-AZ with automatic failover (typically < 60s).



- Redis with replica + automatic failover.



- Web, API, workers all scheduled across zones.







### 9.3 Regional DR







- Primary: `af-south-1` (Cape Town).



- Warm standby: `eu-west-1` (Ireland).



- Cross-region backup replication nightly.



- Documented failover procedure, tested quarterly (Phase 9+).







RTO to fail over to the standby is a few hours at MVP; this



improves to under an hour at GA+6m.







### 9.4 Maintenance







- Rolling updates with `PodDisruptionBudget`.



- Zero-downtime migrations using expand/contract pattern (add



&#x20; columns, backfill, then remove old in a later deploy).



- Maintenance windows announced via the status page.







---







## 10. Observability at scale







### 10.1 Metrics







- HTTP: requests, latency, error rate per route + per tenant.



- DB: connections, query latency, replication lag, partition sizes.



- Redis: memory, evictions, hit rate.



- Queues: depth per queue, task latency, failure rate.



- Business: signups, transactions/min, PAR, active tenants.







### 10.2 Tracing







- OpenTelemetry, sampling at 10% in production.



- Trace IDs propagated from ingress through web, workers, and DB.



- Long-tail traces always sampled (slowest 1% of requests).







### 10.3 Logging







- Structured JSON, one line per event.



- Correlation via `request\_id` and `tenant\_id`.



- Loki retention: 30 days hot, 12 months cold.



- PII scrubbed before shipping to logs.







### 10.4 Cost observability







- Per-tenant CPU, DB, Redis, and egress cost aggregated nightly.



- Alerts when a tenant's cost exceeds their plan allowance.







---







## 11. Load testing







### 11.1 Tool







Locust, run against staging.







### 11.2 Scenarios







| Scenario | Users | Mix |



|---|---|---|



| Teller day | 200 | Deposits, withdrawals, receipts |



| Loan officer day | 100 | Applications, approvals, repayments |



| Group meeting | 50 | Attendance, collections, fines |



| Admin/report | 20 | Dashboards, exports |



| MoMo callback flood | — | Synthetic bursts of 100/s |







Targets:







- 200 concurrent users at H1 with p95 < 500 ms.



- 1000 concurrent users at H2 with p95 < 500 ms.



- Linear scaling of pods under HPA.







### 11.3 Cadence







- Per release (smoke, 50 users, 5 min).



- Monthly full suite.



- Before each phase gate.







### 11.4 Chaos drills







Quarterly:







- Kill Postgres primary → verify failover.



- Kill Redis → verify session handling.



- Kill a web pod → verify no user-visible impact.



- Spike MoMo callbacks 5× → verify queue behavior.







---







## 12. Cost model (rough)







At H2 (500 tenants, 500k members):







| Line item | Monthly estimate |



|---|---|



| RDS Postgres Multi-AZ (r6g.xlarge) | $600 |



| 2 read replicas | $700 |



| ElastiCache Redis (HA) | $200 |



| EKS cluster | $150 |



| Compute (web + workers) | $1,200 |



| S3 (documents + backups) | $100 |



| Cloudflare | $200 |



| SMS/email (variable) | $800 |



| Monitoring | $200 |



| \*\*Total\*\* | \*\*\~$4,150/month\*\* |







Per tenant: \~$8/month. Per member: \~$0.008/month. The Free plan is



subsidized by paid tiers; pricing (Phase 11) targets 60% gross margin.







---







## 13. What we don't do at MVP (and why)







| Not doing | Reason | Revisit at |



|---|---|---|



| Multi-region active-active | Complexity; single region suffices | H3 |



| ClickHouse for analytics | Postgres + read replica handles H2 | H2 reporting load |



| Kafka / event streaming | Redis Streams sufficient | 5M events/day |



| Service mesh (Istio) | Not needed for a monolith | If services are extracted |



| Autoscaling Postgres | RDS vertical scaling is enough | H3 |



| Custom sharding layer | Not needed until a tenant is huge | H3 |



| Feature-complete GraphQL API | REST is fine for our clients | If requested |







---







## 14. Triggers to act







Specific signals that it's time to scale or re-architect:







| Signal | Action |



|---|---|



| p95 UI latency > 500 ms for 24h | Add a web pod (HPA should already) or investigate |



| DB primary CPU > 70% sustained | Move reports to read replica |



| Replica lag > 30s sustained | Increase replica size or reduce replica usage |



| PgBouncer pool wait > 10% | Increase pool or reduce per-request connections |



| Redis memory > 80% | Increase size or reduce cache TTLs |



| A single tenant's cost > 20% of total | Start sharding conversation |



| Audit/transaction table > 500 GiB | Verify partitions + archive job |



| Celery queue depth > 1000 sustained | Add worker pods or split queues |



| Login p95 > 800 ms | Reduce Argon2 memory cost or scale web pods |







---







## 15. Milestones







| Milestone | Trigger | Work |



|---|---|---|



| H1 → H2 | 100 tenants | Add replicas, PgBouncer, partitioning live |



| H2 → H2.5 | 300 tenants | Dedicated report DB or ClickHouse POC |



| H2.5 → H3 | A tenant > 20% of DB | Sharding path for that tenant |



| H3 | 1000+ tenants | Multi-region, ClickHouse, tenant-scoped queues |



| H3+ | 5000+ tenants | Consider extracting reporting service |







---







## 16. References







- `docs/06\_data\_model.md` — schema and partitioning



- `docs/07\_multi\_tenancy.md` — isolation at scale



- `docs/08\_security.md` — controls that must survive scaling



- `docs/14\_runbook.md` — operational procedures



- `docs/19\_implementation\_document.md` — design



- ADR-0001 — Modular monolith



- ADR-0002 — Multi-tenancy via shared DB + RLS



- ADR-0008 — Server-side sessions in Redis



- PostgreSQL docs: partitioning, logical replication



- Celery docs: routing, task acks



