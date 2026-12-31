# 审查 Agent 的版本记录

## 2.0.0 · 导入基线

本仓库从已有的课程代码开始记录。保留在线审查、限定样例演示、命令行、Web、API 和回归测试。课程课件、个人提交包和本地配置独立保存。

```sh
python -m pytest tests -q -rs
python cli.py acm-review samples/cses1643_v1.py --report build/review.json
```

基线验收要求两组用例分别返回 9 和 0。第二组的正确答案为 −3，审查应给出 `changes_requested`。此演示不访问外部模型。
