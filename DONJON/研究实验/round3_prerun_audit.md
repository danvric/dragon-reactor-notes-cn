# Stage 7 / Round 3 发布前审计

日期：2026-12-05

## 一、时间定义

- 单个 TINST 搜索步：`0.8 DAY -> REFUEL 4 channels -> 1.2 DAY`。
- 每步推进 2.0 模拟日；180 步 = 360 模拟日。
- 180 模拟日 = 90 步，不是当前既定长周期目标。
- v16 基线 CSV 有 180 行，Day 字段从 2 递增到 360；Stage 6/7 都将这一长度作为比较范围。

## 二、锁定文件与 SHA256

| 文件 | SHA256 | 说明 |
|---|---|---|
| `stage6_criticality_closed_loop.py` | `615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd` | Round 2 已运行依赖；Stage 7 不修改它 |
| `stage7_expanded_pool_search.py` | `ff1567153cbcea10cac15ec549f061520cc1b19ac9193b95b61c32fb02dec161` | 本次审计修订版 |
| `test_stage7_mock.py` | `4552f3543166ff3d8ab15694875a6c731f1fd74c3c55661e87f614230ad12fd7` | 本次审计修订版软件回归测试 |
| `round3_execution_protocol.md` | `036556d7fbd34509f63a7dc609f83182810e318c64be11b6e101eea4d8fe592d` | 最终运行说明 |

## 三、已完成的离线检查

- Stage 6、Stage 7、Mock 测试均通过 `py_compile`。
- Stage 6 自检 PASS：TINST/时间顺序、完整 4560 项 BURN-INST dump、指标解析和目标排序。
- Stage 7 自检 PASS：Core 6 与 Stage 6 同一确定性候选；Wide 6 有至少一个 rank 31–60 通道，候选动作合法且不重复。
- 随机状态压力检查：8 组不同的正值、非均匀合成 burnup 状态均成功产生 6+6 个唯一候选；只用于代码候选生成，不是 DONJON 物理结果。
- Mock DONJON 端到端与中断恢复 PASS：在第 2 步第 5 个候选触发人为失败；恢复时复用了此前已提交的 4 个候选，只补算第 5–12 个候选，共执行 8 次续跑调用；确认 12 个分支都使用相同父 FMAP；最终受保护文件逐字节恢复。
- 依赖的 Stage 6 SHA256 精确匹配；Stage 7 脚本引用的初态 SHA、v16 source blob 与 v16 CSV blob 与已审计固定值一致。
- DONJON deck 结构继承 Stage 6 的已审计时序；前十步/20 天完整 FMAP Native/Restart 数组等价性已有 Stage 4F 的 72,960 个标量对照证据。Stage 7 不把 Stage 4F 夸大为当前新轨迹的 Native-vs-Restart 独立验证。

## 四、实验设计解释边界

- Core 6：top-30，heat sum >= top-4 sum 的 0.72。
- Wide 6：top-60，至少一个 rank 31–60 通道，heat sum >= top-4 sum 的 0.60。
- 因此 Wide 是组合扩域策略（通道池扩大 + 热度门槛放宽），不是纯粹只改变 top-30/top-60 的单因素消融。
- 每一步 Core/Wide 在相同父 FMAP 上成对评估；12 个候选的赢家成为唯一后续状态。因此最终轨迹是混合候选竞争产生的轨迹，不是两条独立的 Core-only 和 Wide-only 策略轨迹。
- 固定 LZC、固定每步时间、四通道动作与目标排序保持不变。

## 五、尚未完成、必须在用户 DONJON 根目录核验的内容

本环境无法访问用户本机 DONJON 可执行文件和 `SetBurnup_orig.c2m`，所以不能代替本机做真实 DONJON 预检或物理运行。正式运行前仍必须在本机执行：

1. `sha256sum` 文件指纹检查。
2. `python3 -m py_compile ...`。
3. Stage 7 `--self-test-only`。
4. `python3 test_stage7_mock.py`。
5. `--dry-run --steps 180 --budget 12 --seed 20261205`，确认本机初态 SHA、v16 source/CSV hash、380 通道列表、DONJON root 与 deck 指令数均通过。

只有最后一条正式 180 步/360 天运行产生的 DONJON 数值，才能用于 Round 3 物理结果结论。

## 六、结项口径

Round 3 是当前固定 LZC、180 步/360 天动态换料优化研究计划中的最后一次完整长周期搜索。运行有效后执行数据审计和报告收尾，不再预先安排第四次完整 360 天运行。若结果没有达到 180/180 联合可行，结论应明确写为“当前模型和搜索策略未找到全周期联合可行轨迹”。多随机种子统计、动态 LZC 控制、真实机组安全分析不属于本轮范围，不能宣称已经完成。