# RAG MVP v1 评测

需要 Python 3.11+，脚本和测试仅使用标准库。从仓库根目录运行。

```powershell
python -m unittest discover -s eval/tests -v
python eval/scripts/run_eval.py --mode offline
python eval/scripts/compare_baseline.py --mode offline
```

`run_eval.py` 输出 JSON 指标，`compare_baseline.py` 写入 `eval/reports/benchmark_report.md`。语料是四份虚构技术文档，每份八页。离线模式在目标文档内评分，使用同一份问答集与页码金标。质量结果可重复，首字耗时会随机器负载波动。

实时模式需要已经启动的 FastAPI 和解析 Worker。默认用 `dev_rag_eval` 登录，因此本地 FastAPI 需开启 `APP_ENV=dev`。每次运行会在该账号下上传四份测试 PDF。可用 `--login-code`、`--timeout`、`--ready-timeout` 或 `--poll-interval` 覆盖默认值。

```powershell
python eval/scripts/run_eval.py --mode live --base-url http://127.0.0.1:8000
python eval/scripts/compare_baseline.py --mode live --base-url http://127.0.0.1:8000 --output eval/reports/live_report.md
```

提供 `--baseline-url http://127.0.0.1:8001` 可对比另一套服务。实时模式能评估引用、拒答和首字延迟，现行 SSE 契约只返回最终引用，因此实时 Recall@5 标记为不可观测。报告中的协议或请求错误会让脚本返回非零退出码。
