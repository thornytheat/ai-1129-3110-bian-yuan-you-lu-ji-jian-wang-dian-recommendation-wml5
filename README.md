> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 边远邮路寄件网点推荐

乡镇揽投调度员通过寄件中转单核对候选。道路图最短路、停运边与班次、截单和中转代价。

## 开始验证

```sh
docker compose up -d --build
docker compose exec -T app pytest -q
docker compose exec -T app python -m parcelpath.cli search primary
```

本地端口为 `18209`。查询接口为 `POST /api/v1/search`，接口清单位于 `/docs`。通过接口或 CLI 使用。

```sh
docker compose exec -T app python -m parcelpath.cli cases
docker compose exec -T app python -m parcelpath.cli search exception
docker compose exec -T app python -m parcelpath.cli evaluate --cutoff 5
```

试跑排序能否接班，以及有限补评名额先发给哪些网点：

```sh
# 查看接班裁定与本批补评规划（台账默认落在 workbench/review_<单据>.jsonl）
docker compose exec -T app python -m parcelpath.cli handoff primary --quota 2
# 提交一批补评（{"batch_id":"b1","ratings":{"W-13":2}}）后重新裁定
docker compose exec -T app python -m parcelpath.cli supplement secondary 补评.json
```

## 输入和复核

- 使用 `GET /api/v1/cases` 获取完整查询样例。将 `request` 对象发送到搜索接口，可修改业务条件进行复盘。
- 若需使用新台账，将文件挂载到容器并执行 `python -m parcelpath.cli inspect 请求.json --ledger 台账.json`。
- `results` 是放行且位于截位内的候选。`alternatives` 保留同一排序中的截位外项。`rejections` 带裁决理由和证据。
- 接班复盘：`GET /api/v1/cases/{key}/handoff` 返回试跑版与基线版排序、三态裁定（试跑接班/维持现网/暂缓接班）和补评名额规划；`POST /api/v1/cases/{key}/supplement` 追加一批补评并重新裁定。已签发网点的重复补评返回 409，原结论不被覆盖。
- [字段及计算](docs/SPEC.md) · [模块与边界测试](docs/DEPTH.md)

| 业务模块 | 查询入口 |
|---|---|
| `dispatch_request` | `/api/v1/dispatch_request` |
| `road_schedule` | `/api/v1/road_schedule` |
| `route_neighbors` | `/api/v1/route_neighbors` |
| `acceptance_window` | `/api/v1/acceptance_window` |
| `dispatch_value` | `/api/v1/dispatch_value` |
| `waybill_review` | `/api/v1/waybill_review` |
