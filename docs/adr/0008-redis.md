# 0008 引入 Redis，PostgreSQL 为准

- 状态：已采纳（2026-12-23，用户：“引入redis”“redis的使用应该参考最佳实践，而不是仅仅用来通知”，用法和降级原则经用户同意，Q-287、Q-288）
- 来源：前端架构讨论中“操作之后怎样刷新”，随后扩大到 Redis 的全部用途。

## 决定

1. **PostgreSQL 是必需的服务，Redis 只用来加速和传递消息**。Redis 中的数据丢失后都能重建；Redis 停机或变慢时系统自动降级，功能不中断。
2. Redis 用于变化通知、登录会话缓存、限流、共用资料缓存和问 AI 断线续传。
3. 不放入 Redis：业务数据的唯一副本、后台任务、幂等键、防止并发修改的锁、学生资料的缓存。
4. 后台任务仍用 PostgreSQL 任务表，[ADR 0005](0005-processes-task-table-and-postgresql.md) 不变。

各用途的做法和降级方式见[后端架构](../design/architecture/backend.md)第 9 节。

## 理由

- 必须同时正常的服务越多，系统整体的可用时间越短。以 PostgreSQL 为准，可以得到 Redis 的速度，而不增加一个会使系统停止的服务。
- 任务和幂等键必须与业务写入在同一事务中提交。Redis 不参与数据库事务，会出现数据已写入而任务未登记的情况。
- Redis 的锁可能在操作完成前过期，不能单独保证数据正确；并发修改由数据库的行锁和版本号处理。
- 学生资料的可见范围因人而异，缓存后容易越权读取，且敏感数据多存一份。

未采用的方案：

- **会话只存 Redis**：实现更简单，但 Redis 停机时所有人都不能使用系统。
- **不引入 Redis，用 PostgreSQL `LISTEN/NOTIFY`**：单台服务器上可以满足通知需要，但限流计数、续传和多个网页进程共享状态仍需另行实现。
- **定时轮询代替通知**：有延迟，没有变化时也产生请求。

## 影响

- 部署和本地开发增加一个 Redis 服务，只在内部网络访问，不需要备份。
- 每项用途都要实现并测试 Redis 不可用时的处理。
- 参考：Redis 官方文档的[缓存](https://redis.io/docs/latest/develop/use-cases/cache-aside/)、[发布订阅](https://redis.io/docs/latest/develop/pubsub/)、[内存淘汰](https://redis.io/docs/latest/develop/reference/eviction/)、[分布式锁](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)。
