# Stage 4F：十步递归完整 FMAP 检查点审计

日期：2026-12-05  
分支：`research/pso-audit-2026-12-05`  
状态：**真实 DONJON 5.0.12 实跑 PASS**  
脚本：`stage4f_ten_step_fmap_chain_audit.py`  
脚本 SHA-256：`c0be1b06c868135b2e2deadd12ab288d731498d6decd625cf12baedd03b83409`  
v16 动作源 Git blob SHA-1：`efbd5d29d787a302ced70a7b68ebe04556b6472b`

## 1. 目的

Stage 4D 验证完整 FMAP 的二进制导出与独立进程导入；Stage 4E 验证 v16 前五步、10 天递归链。本阶段将相同方法扩展到前十步、20 天，验证连续多个独立进程恢复后，TINST 所需状态是否仍与同进程 Native 路径一致。

## 2. 固定实验条件与真实运行

- 软件：用户本机 DONJON 5.0.12。
- 动作源：DONJON 根目录的 `ai_loop16_v16.csv` 前十行；运行前 Git blob SHA-1 和 10 步通道/方向均校验通过。
- 每步：`0.8 DAY → REFUEL → 1.2 DAY`，2 天/步，共 20 天。
- Native：同一 DONJON 进程逐步执行 TINST/MID，首步新建 FLUX，后续步骤沿用并更新同一连续路径中的 FLUX。
- Restart：每步独立进程导入上一步完整 FMAP，执行当前 TINST/MID，再导出下一份完整 FMAP。
- 对照点：step 3–10，每步在 TINST 后、当前 MID（FLUD/FLPOW）前。
- 对照数组：4560 项 `BURN-INST` 与 4560 项 `BUND-PW`，每种数组分两块、每块 2280 项读取。
- 阈值：两组数组各自 `max(abs(Native - Restart)) ≤ 5.0e-5`。
- 最大调用预算：2 次初始检查点生成 + 8 步 × 8 次数组分块对照 = 66 次 DONJON 调用。

完整 FMAP 使用 Stage 4D/4E 已实测成功的 `SEQ_BINARY ... :: FILE '<absolute path>' ;`、`FMSCPTO := FMAP ;` 与 `FMAP := FMAP FMSCPTI ;` 语法，不使用 RESINI 数组重建。

## 3. 正式结果

<badge>真实 DONJON PASS</badge>

| 步骤 | BURN-INST 非零差异 | BURN maxΔ | BUND-PW 非零差异 | POWER maxΔ | 判定 |
|---|---:|---:|---:|---:|---|
| 3 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 4 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 5 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 6 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 7 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 8 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 9 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| 10 | 0/4560 | 0 | 0/4560 | 0 | PASS |

8 个对照点合计比较 **72,960 个标量值**（8 × 4560 × 2），全部逐项一致，最大差值为 0；严格通过预设的 (5.0\times10^{-5}) 阈值。

### 检查点递归产物

| 检查点 | 文件大小 | SHA-256 |
|---|---:|---|
| FMAP_1 | 263,104 bytes | 初始导出成功 |
| FMAP_2 | 336,368 bytes | 独立进程导入/推进/导出成功 |
| FMAP_3 | 409,632 bytes | `677ef7d8ac22d6d033a5bcebd788cb65944be8d03a2dddc6e1fe75a807086e2d` |
| FMAP_4 | 482,896 bytes | `bd2bda1fcb53775e4603ff7fc9b0217203f75dcf038f95e2888771b21c31bf24` |
| FMAP_5 | 556,160 bytes | `36b8128f518af752c773a2b035e8df3919f0ac5cefdafa9fa738ad04d92fadbd` |
| FMAP_6 | 629,424 bytes | `31fcadb7f52c50fdaa9d3258c15c9d46dbc9154fa16de02c77072a27a3ccfdea` |
| FMAP_7 | 702,688 bytes | `e6750e4ec1cffdf471911401a2fa00d5ca9448bb4952daff3a05330d3f2dc4d6` |
| FMAP_8 | 775,952 bytes | `ed3fbd3f8bcf93d12d9a337e9086f02cb08fbf8dca8884539b44bde97094e1a7` |
| FMAP_9 | 849,216 bytes | `dcf67605f150fe879910043788da4320db32a13771b8794b012b239b1b25bd28` |
| FMAP_10 | 922,480 bytes | `6e7d2a5a1bea944ba159a2f3d21e9c79271da3a46968a78a7b5dccf8f198a7de` |

实际结束状态：`SetBurnup.c2m`、两个 `Candu6.x2m` 和原始 `Candu6.result` 均已恢复；临时 FMAP 检查点已清理。

## 4. 结论

**Stage 4F PASS。** 在固定 v16 动作轨迹的前十步/20 天内，完整 FMAP 检查点递归恢复后，step 3–10 的 BURN-INST 与 BUND-PW 全量数组均与同进程 Native 路径逐项完全一致。

结合 Stage 4D 的独立进程恢复与 Stage 4E 的五步递归测试，当前已完成：
- 完整 FMAP 二进制检查点能在独立 DONJON 进程中恢复并继续计算；
- 完整 FMAP 检查点能在连续十步/20 天测试轨迹中递归传递；
- TINST 后关键的 BURN 与 POWER 数组在本次 8 个对照点全部精确一致。

因此，可**结项“完整 FMAP 检查点机制在给定 v16 前十步/20 天窗口内的递归状态恢复工程验证”**。旧的仅写回 BURN 或 BURN+POWER 数组重建方案不再作为主检查点方案。

## 5. 结论边界

本阶段比较的是两个 4560 项数组，不是 FMAP 所有记录逐字段导出的全量差分。此脚本也没有比较每步 Keff/PPF，更没有完成新临界性目标的 180 步/360 天优化、动态 LZC 控制闭环或任何机组安全许可验证。历史 v16 仍是旧目标下的 180 步基线，不能冒充新目标结果。

本次通过证明的是状态续算基础设施在 20 天窗口内的可重复性，不证明 v16 之后的全周期换料轨迹满足新目标。

## 6. 官方依据

- Polytechnique Montréal Merlin，*A User Guide for DONJON Version 5*，IGE–344，第 3.13 节、表 30/31、第 9.1 节表 107：<https://merlin.polymtl.ca/downloads/IGE344.pdf>
- Merlin 官方 Version5 发布页：<https://merlin.polymtl.ca/version5.htm>
- Merlin 官方 FAQ 关于 CLE-2000 文件清理与 `FILE` 属性：<https://merlin.polymtl.ca/faq5.htm>
