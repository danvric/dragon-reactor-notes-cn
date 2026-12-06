# 换料闭环工具目录

此目录只保留本目录独有的历史辅助脚本。早期复制进来的重复脚本已移除副本，统一使用下列原始位置：

| 脚本 | 唯一保留位置 | 说明 |
|---|---|---|
| auto_run.py | ../../自动化/auto_run.py | 旧版单次 DONJON 调用封装 |
| baseline30.py | ../../状态续算/baseline30.py | 早期 30 步贪心基线 |
| check_bug.py | ../../状态续算/check_bug.py | 旧历史重放问题核查 |
| collect_data.py | ../../状态续算/collect_data.py | 早期样本采集 |
| dump2.py | ../../状态续算/dump2.py | 燃耗/功率场导出 |
| loop5.py | ../../状态续算/loop5.py | 五步连续性试验 |
| replay_csv.py | ../../状态续算/replay_csv.py | 历史 CSV 回放 |
| scan_k.py | ../../状态续算/scan_k.py | 旧换料数扫描 |
| verify_restart.py | ../../状态续算/verify_restart.py | 旧状态续算验证 |

本目录仍保留独有脚本：dump_state.py、parse_dump.py、publish.py、tidy.py。这些工具属于历史工作流；Gate 0–3 最终实验使用的版本与运行器以 研究归档/ 的归档清单为准。

删除的是 Git 仓库中的重复副本，不是原始工作目录中的文件，也没有改变唯一保留版本的代码内容。
