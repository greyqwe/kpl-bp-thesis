# KPL BP 答辩演示 20261121

在带 Python 3.11 x64 的 Windows 上解压此包。从解压目录运行：

```powershell
py -3.11 -m venv .venv-bp
.venv-bp\Scripts\python.exe -m pip install -r requirements-bp.txt
.venv-bp\Scripts\python.exe -X utf8 bp_server_v8_11.py
```

服务显示地址后访问 http://127.0.0.1:8765/kpl_bp_strategy.html 。选择双方战队和首发后，点击顶部「启用论文演示」。预测栏显示实际模型、历史截止日期和该方案对应的年总回放成绩。

```powershell
.venv-bp\Scripts\python.exe -X utf8 scripts/rescore_annual_finals.py
```

此命令用存档中的候选和实际动作复算论文截至决赛的累计回放表及各场变化。54 场 BO 等权 Top8 为固定历史 65.54% 和更新历史 69.10%。答辩包包括演示和累计评分复算所需文件，完整训练数据及历史实验环境保留在项目档案中。
