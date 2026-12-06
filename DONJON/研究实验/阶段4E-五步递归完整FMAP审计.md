# Stage 4E：五步递归完整 FMAP 检查点审计

日期：2026-12-05  
适用分支：`research/pso-audit-2026-12-05`  
脚本：`stage4e_five_step_fmap_chain_audit.py`  
脚本 SHA-256：`69516cebf992371e92d658c79f412eecf28fd2965c46d840c8aa38f738b87842`

## 1. 研究问题

Stage 4D 已在真实 DONJON 5.0.12 环境验证：完整 FMAP 可以通过 `SEQ_BINARY` 导出，并在独立进程导入后继续执行 TINST。本阶段进一步检查完整 FMAP 检查点能否递归传递，而不只是完成一次重启。

验收对象是每步 TINST 后、当前步 MID 前的 4560 项 `BURN-INST` 与 4560 项 `BUND-PW`。本实验不把只比较 Keff/PPF 标量视为状态等价证据。

## 2. 固定实验条件

- 动作序列：v16 CSV 第 1–5 步。
- 每步时序：`0.8 DAY → REFUEL → 1.2 DAY`，共 2 天/步、10 天。
- Native：同一 DONJON 进程逐步推进；首次 MID 建立 FLUX，后续 MID 复用连续流程中的 FLUX。
- Restart：每步独立进程，导入上一完整 FMAP 检查点，执行当前步，再导出下一完整 FMAP。
- 先生成 step 1、step 2 检查点；对 step 3、4、5 分别比较 Native 与 Restart。
- 预算：2 次初始检查点生成 + 24 次 BURN/POWER 分块导出对照，共 26 次 DONJON 调用。

完整 FMAP 的导出/导入沿用 Stage 4D 实测语法：导出使用 `FMSCPT1 := FMAP ;`；在 FMAP 对象已存在的独立 deck 中导入使用 `FMAP := FMAP FMSCPT1 ;`，并通过 `SEQ_BINARY ... :: FILE '<absolute path>' ;` 保留检查点文件。

## 3. 执行结果

用户环境实跑通过：

- `py_compile`：PASS。
- `--self-test-only`：PASS。
- 两个初始检查点均成功生成：FMAP_1 为 263,104 bytes；FMAP_2 为 336,368 bytes。
- step 3、4、5 的 BURN-INST 与 BUND-PW 数组均完整读回，各自覆盖 1–4560 项。
- 正常结束后恢复 `SetBurnup.c2m`、两个 `Candu6.x2m` 和原始 `Candu6.result`；临时 FMAP 检查点已清理。

| 对照点（TINST 后、当前 MID 前） | BURN-INST 非零差异 | BURN 最大绝对差 | BUND-PW 非零差异 | POWER 最大绝对差 | 判定 |
|---|---:|---:|---:|---:|---|
| step 3 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| step 4 | 0/4560 | 0 | 0/4560 | 0 | PASS |
| step 5 | 0/4560 | 0 | 0/4560 | 0 | PASS |

三步的 BURN 与 POWER 均逐项完全一致，最大差值为 0，严格满足实验阈值 (5.0\times10^{-5})。

## 4. 结论与边界

**Stage 4E PASS。** 在 v16 前五步、10 天的给定动作与物理时序下，递归导出/导入完整 FMAP 后，step 3–5 的 TINST 输入状态关键数组（BURN-INST、BUND-PW）与同进程 Native 路径逐项完全一致。结合 Stage 4D 的独立进程导入实测，完整 FMAP 检查点路线已通过单次恢复与五步递归恢复两层验证。

这不是“所有 FMAP 记录逐字段相等”的证明：本阶段明确逐项比较的是 BURN-INST 与 BUND-PW 两个 4560 项数组；没有对 FMAP 的每一种记录做全字段差分。此阶段也没有比较 Keff/PPF，也没有验证 180 步/360 天闭环、动态 LZC 控制或任何机组安全边界。

因此，当前结论仅是：**在已测试动作和 10 天窗口内，完整 FMAP 检查点可递归恢复 TINST 所需的 BURN/POWER 状态；可以进入更长窗口的递归压力测试，但不能直接宣称 180 步闭环已验证。**

## 5. 复现

在 DONJON 根目录执行：

```bash
python3 -m py_compile stage4e_five_step_fmap_chain_audit.py
python3 -u stage4e_five_step_fmap_chain_audit.py --self-test-only
python3 -u stage4e_five_step_fmap_chain_audit.py
```

验收必须同时满足：真实 DONJON 返回成功、FMAP 检查点真实生成、step 3–5 的 BURN/POWER 全部读回且逐项差值在 (5.0\times10^{-5}) 内、结束后原始输入文件恢复。离线自检不能代替真实 DONJON 实跑。

## 6. 下一阶段

建议 Stage 4F 将同一方法扩展到前 10 步（20 天），继续逐步比较 Native/Restart 的 BURN-INST 与 BUND-PW；若通过，再评估更长窗口。保持实验分支隔离，不修改 main，不运行 180 步优化闭环，直到长窗口状态验证与独立的动态控制建模完成。
