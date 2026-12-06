# CANDU-6 研究归档

本目录是 Gate 0–3 最终证据与研究记录的唯一归档入口。建议将本地归档程序生成的带时间戳归档文件夹放在这里。

## 当前归档策略

GitHub 保存可版本控制、便于同行审查的内容：

- Gate 0–3 运行器、审计器、版本信息和实验参数；
- progress.json、结果报告、归档审计、恢复记录和异常恢复记录；
- CSV、JSON、JSONL、README、复现说明和较小图表；
- 文件清单、SHA256 和完整检查点 registry；
- 经来源、修改状态和许可核查后可公开分享的最小模型输入集。

以下内容不直接放入 GitHub：

- DONJON 安装目录、编译二进制与运行库；
- 大型完整 FMAP 二进制检查点；
- 过大的原始日志包或临时 scratch 文件；
- 尚未完成来源/许可核查的模型或算例输入；
- 论文草稿、投稿稿件、manuscript 或导师批注稿。

**本次归档远端状态：** 本地归档 manifest 记录 1,203 个文件已复制；GitHub 对应目录有 923 个文件，其中 287 个 `.c2m/.x2m` 输入文件没有进入远端（192 个 `.c2m`、95 个 `.x2m`），与根目录 `.gitignore` 的 `data/`、`Candu6.x2m` 等规则一致。不能将 `copy_status=copied` 理解为已经 push。具体计数和核验方法见 [带时间戳归档中的远端核验报告](./CANDU6_Research_Archive_20261206_215227/远端归档核验_20261206.md)。

大型 FMAP 检查点留在本地持久存储。归档清单记录原路径、文件大小、已有 SHA256、Gate/候选 ID 与审计依据。不要删除本地 stage7_round3_replay_state/、stage8_gate2_factorial_state/、stage9_gate3_beam2_state/ 及对应 backup 目录。

## 本地归档程序

使用 prepare_candu6_research_archive.py。先执行无 DONJON 调用的软件自检：

    python3 -m py_compile prepare_candu6_research_archive.py
    python3 -u prepare_candu6_research_archive.py --self-test-only

然后从 DONJON 根目录盘点并复制证据。若要让程序直接把归档输出到本地 Git clone，可传入 --repo-root：

    python3 -u prepare_candu6_research_archive.py --root /mnt/e/Programming/Ubuntu22/Version5.0/Donjon --repo-root "/你的dragon-reactor-notes-cn本地克隆目录"

默认不复制全部压缩原始日志，以避免仓库过大；失败候选日志仍会被保留。只有在明确需要整批压缩原始输出时，才额外添加 --include-raw-logs（默认上限 160 MiB）。

默认归档程序只复制，不移动、删除或修改原始文件；运行结束必须人工检查 00_管理与清单/ 的 inventory、run registry、checkpoint registry 和 archive manifest。归档程序不自动 commit/push。确认后再用 Git 添加生成的归档子目录并推送。

## 研究口径入口

- [Gate 0–3 研究口径与实验总表](./研究口径与实验总表.md)
- [项目总览](../项目总览.md)
- [证据表](../换料闭环/证据表.md)

**论文稿不会保存在此目录，也不应提交到本仓库。**
