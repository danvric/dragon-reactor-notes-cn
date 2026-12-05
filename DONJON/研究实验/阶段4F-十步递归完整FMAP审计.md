# Stage 4F：十步递归完整 FMAP 检查点审计

日期：2026-12-05  
分支：`research/pso-audit-2026-12-05`  
状态：待用户在 DONJON 5.0.12 环境真实执行  
脚本：`stage4f_ten_step_fmap_chain_audit.py`  
脚本 SHA-256：`c0be1b06c868135b2e2deadd12ab288d731498d6decd625cf12baedd03b83409`

## 1. 目的

Stage 4D 已验证完整 FMAP 的二进制导出与独立进程导入；Stage 4E 已在 v16 前五步、10 天递归链中验证 step 3–5 的 `BURN-INST` 与 `BUND-PW` 各 4560 项逐项一致。本阶段把相同方法扩展到前十步、20 天，为是否结束当前状态续算验证工作提供更长窗口证据。

## 2. 与 Stage 4E 一致的物理对照

- 动作源：DONJON 根目录 `ai_loop16_v16.csv` 前十行（兼容 `换料闭环/` 子目录）；脚本校验 Git blob SHA-1 `efbd5d29d787a302ced70a7b68ebe04556b6472b`，并逐项校验通道及方向；用户的 DONJON 根目录布局已纳入默认查找位置。
- 每步：`0.8 DAY → REFUEL → 1.2 DAY`，2 天/步，共 20 天。
- Native：在同一 DONJON 进程中逐步执行 TINST/MID；第一步建立 FLUX，后续步骤复用并更新连续路径中的 FLUX。
- Restart：每一步在独立 DONJON 进程中导入前一步完整 FMAP，执行当前 TINST/MID 并导出下一完整 FMAP。
- 比较点：step 3–10，每步当前 TINST 后、当前 MID 前。
- 比较数组：完整 4560 项 `BURN-INST` 与 4560 项 `BUND-PW`，每种数组分两块各 2280 项导出。
- 验收阈值：两组数组各自 `max(abs(Native - Restart)) ≤ 5e-5`；任一步超差立即终止，不继续传播该检查点。

完整 FMAP 序列化继续使用 Stage 4D/4E 已由用户真实运行验证的 `SEQ_BINARY ... :: FILE '<absolute path>' ;`、`FMSCPTO := FMAP ;` 与导入语法 `FMAP := FMAP FMSCPTI ;`。本阶段不使用 RESINI 重建 FMAP。

## 3. 调用预算

最多 66 次 DONJON 调用：2 次生成 FMAP_1/2；step 3–10 共 8 步，每步 Native 4 次数组分块导出、Restart 4 次数组分块导出。若中间步骤超差会提前停止，实际调用数更少。Native 每次从原始初态重放到当前步骤，Restart 每次从前一步 FMAP 检查点恢复。

## 4. 当前准备验证记录

| 检查项 | 本地验证状态 | 说明 |
|---|---|---|
| Python 编译 | PASS | `py_compile` |
| deck 结构自检 | PASS | 十步动作数、Native/Restart 顺序、检查点语句、数组分块和指令数限制 |
| CSV 校验器 | PASS（合成输入） | 已验证 Git blob SHA1 计算和动作字段解析逻辑；真实本地 CSV 会在正式运行前再次校验 |
| ZIP 包完整性 | PASS | `unzip -t` |
| DONJON 5.0.12 实跑 | **待执行** | 尚未由本阶段脚本完成，不能提前标为物理 PASS |

## 5. 正式结果（待用户实跑后填写）

| 步骤 | BURN maxΔ | POWER maxΔ | 结果 |
|---|---:|---:|---|
| 3 | 待运行 | 待运行 | 待运行 |
| 4 | 待运行 | 待运行 | 待运行 |
| 5 | 待运行 | 待运行 | 待运行 |
| 6 | 待运行 | 待运行 | 待运行 |
| 7 | 待运行 | 待运行 | 待运行 |
| 8 | 待运行 | 待运行 | 待运行 |
| 9 | 待运行 | 待运行 | 待运行 |
| 10 | 待运行 | 待运行 | 待运行 |

## 6. 通过后的结论边界

若真实运行退出码为 0，且 step 3–10 的 BURN/POWER 均在 `5e-5` 内，则可以结论为：在该固定 v16 动作轨迹的前十步/20 天窗口内，完整 FMAP 递归 Restart 对 TINST 所需的 BURN 与 POWER 数组，与同进程 Native 路径通过逐项数值对照。届时可结束“完整 FMAP 检查点在 20 天内递归状态恢复”的阶段性工程验证。

即使 Stage 4F 通过，也不能声称：所有 FMAP 字段逐字段独立比较已完成；新的 180 步/360 天临界性目标优化已完成；动态 LZC 控制闭环已建模；或 CANDU-6 机组安全边界已经验证。历史 v16 180 步结果仍是旧目标下的历史基线。

## 7. 官方依据

- Polytechnique Montréal Merlin，*A User Guide for DONJON Version 5*，IGE–344，第 3.13 节、表 30/31、第 9.1 节表 107：<https://merlin.polymtl.ca/downloads/IGE344.pdf>
- Polytechnique Montréal Merlin 官方 Version5 发布页：<https://merlin.polymtl.ca/version5.htm>
- Merlin 官方 FAQ 关于 CLE-2000 文件清理与 `FILE` 属性：<https://merlin.polymtl.ca/faq5.htm>
