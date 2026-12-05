# Stage 4F：十步递归完整 FMAP 检查点审计（DONJON 5.0.12）

## 本阶段要回答的问题

Stage 4D 已验证完整 FMAP 可以导出并在独立 DONJON 进程中重新导入；Stage 4E 已在 v16 前五步、10 天递归链中验证 step 3–5 的 4560 项 `BURN-INST` 与 4560 项 `BUND-PW` 均与连续 Native 路径逐项一致。本阶段把同一验证扩展到前十步、20 天，不更换已实测通过的 DONJON 语法和数组解析器。

**本阶段不是 180 步/360 天闭环试验。** 它只验证前十步范围内完整 FMAP 的递归状态传递。

## 文件与依赖

将 `stage4f_ten_step_fmap_chain_audit.py` 放入 DONJON 根目录。保留现有文件：

- `stage4_state_timing_audit.py`
- `stage3_batch_experiment.py`（必须是 SHA-256 `f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56` 的已验证版本）
- `SetBurnup_orig.c2m`
- `rdonjon`、两个 `Candu6.x2m`、`SetBurnup.c2m`
- `ai_loop16_v16.csv`（直接放在 DONJON 根目录，与本脚本同目录；也兼容 `换料闭环/ai_loop16_v16.csv` 子目录；文件必须与研究分支中的原文件完全一致）

脚本会校验 CSV 的 Git blob SHA-1：`efbd5d29d787a302ced70a7b68ebe04556b6472b`，并逐行验证前十步四个通道与方向。脚本优先从**本脚本所在目录**读取 `ai_loop16_v16.csv`，同时检查 Stage 3 runner 的项目根目录，不存在时再回退检查 `换料闭环/` 子目录；校验不通过时会在执行任何 DONJON 计算前停止。

## 运行命令

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon
sha256sum stage4f_ten_step_fmap_chain_audit.py
python3 -m py_compile stage4f_ten_step_fmap_chain_audit.py
python3 -u stage4f_ten_step_fmap_chain_audit.py --self-test-only
python3 -u stage4f_ten_step_fmap_chain_audit.py
```

脚本 SHA-256：`c0be1b06c868135b2e2deadd12ab288d731498d6decd625cf12baedd03b83409`。

## 固定实验设计

- 动作源：研究分支 `DONJON/换料闭环/ai_loop16_v16.csv` 第 1–10 行。
- 每步：`0.8 DAY → REFUEL → 1.2 DAY`，总计 2 天/步、20 天。
- Native：同一 DONJON 进程逐步推进；第 1 步建立 FLUX，后续步骤沿用并更新同一连续路径中的 FLUX。
- Restart：每一步由独立进程导入上一完整 FMAP，执行当前 TINST 和 MID，再写出下一完整 FMAP。
- 比较点：step 3–10，每步当前 TINST 后、当前 MID（FLUD/FLPOW）前。
- 比较量：完整 4560 项 `BURN-INST` 与 4560 项 `BUND-PW`，分两段各 2280 项导出。
- 通过阈值：两组数组各自 `max(abs(Native - Restart)) ≤ 5e-5`。
- 任一步未通过，立即停止，不将不一致检查点传播到下一步。

最大调用预算：2 次初始完整 FMAP 检查点生成 + 8 个步骤 × Native/Restart 各 4 次分块数组导出 = **66 次 DONJON 调用**。这是最大预算，提前失败时调用数会更少。

## 自我保护与结果判读

运行前，脚本会校验 DONJON runner SHA、v16 CSV Git blob SHA、初始 `SetBurnup_orig.c2m` SHA，并拒绝覆盖已存在的 `FMSCPTI` 或 `FMSCPTO`。运行期间会备份 `SetBurnup.c2m`、两个 `Candu6.x2m` 和原始 `Candu6.result`；正常结束、异常和 Ctrl+C 都会尝试恢复这些文件，并清理临时 FMAP 检查点。若 Python 被强制 `kill -9` 或机器断电，`finally` 无法执行；此时不要直接删除残留检查点后重跑，应先检查四个保护文件是否需要从备份恢复。

- 退出码 `0`：脚本完整完成，step 3–10 的两组数组均通过。
- 退出码 `2`：至少一步状态差异超过阈值或审计未完整完成；不得启动 180 步检查点闭环。
- 退出码 `3`：保护文件恢复失败，或临时 FMAP 检查点清理失败；先按终端警告人工检查，禁止直接重跑。

`--self-test-only` 只检查 Python 构造出的 deck、顺序、分块和指令数，不调用 DONJON；真正的 PASS 必须来自最后一条真实运行命令。

## 官方依据

- DONJON 5 官方用户指南 IGE–344：第 3.13 节说明 `TINST` 更新 FMAP；表 30/31 定义 TINST、TIME 与 REFUEL 的输入结构；第 9.1 节表 107 列出 FMAP 目录记录，包括 `STATE-VECTOR`、`FLMIX`、`BURN-INST`、`BUND-PW`、`BUND-PW-INI`、`FLUX-AV`、`REF-SHIFT`、`REF-VECTOR`、`REF-SCHEME`、`REF-RATE`、`REF-CHAN`。
  - https://merlin.polymtl.ca/downloads/IGE344.pdf
- Polytechnique Montréal Merlin 官方 Version5 页面列出 DONJON 5.0.12 与相关发布信息。
  - https://merlin.polymtl.ca/version5.htm
- Merlin 官方 FAQ 说明，若输出文件需要在 CLE-2000 `kdrcln` 清理后保留，必须在序列文件声明中使用 `FILE` 属性。
  - https://merlin.polymtl.ca/faq5.htm

## 结论边界

Stage 4F PASS 只代表在 v16 前十步、20 天这一条固定动作轨迹中，完整 FMAP 递归 Restart 对 TINST 所需的 BURN/POWER 数组，与 Native 路径通过了逐项数值对照。它不等于 FMAP 的每一种记录都已逐字段导出比较，也不等于 180 步/360 天优化、动态 LZC 控制或机组安全边界已经验证。
