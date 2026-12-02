> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 文旅联票退款引导实验

文旅联票售后运营维护联票退款入口引导曝光，生成受保障频道保护的退款导流决策。联票产品运营为正常未核销联票安排退款引导，已部分使用、争议和团体订单优先走保障入口。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m pass_refunds demo
PYTHONPATH=src python3 -m pass_refunds seed
PYTHONPATH=src python3 -m pass_refunds request sample_data/request.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `museum pass`。导流暂停或流量比例失衡时仍保留客服入口。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18212/healthz
curl -sf http://127.0.0.1:18212/routes
curl -sf http://127.0.0.1:18212/api/refunds/entry \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
```

`seed`、`request`、`publish`、`rollback`、`health`、`routes`、`serve` 可通过 `python3 -m pass_refunds --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.sqlite`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
