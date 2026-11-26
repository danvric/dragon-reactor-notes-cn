# ts_optimizer.py (禁忌搜索 - 直接可跑)
import random
import csv
import math

from auto_run import evaluate

with open("channels_list.txt", "r") as f:
    valid_channels = [line.strip() for line in f if line.strip()]
NUM_CHANNELS = len(valid_channels)


def calc_score(keff, ppf):
    if keff is None or ppf is None:
        return -999.0
    if ppf > 1.4:
        return keff - 50.0 * (ppf - 1.4)
    return keff - 0.005 * (ppf - 1.0)


class TabuSearch:
    def __init__(self, max_iter=20, tabu_tenure=5, neighbor_size=20):
        self.max_iter = max_iter
        self.tabu_tenure = tabu_tenure  # 禁忌长度
        self.neighbor_size = neighbor_size  # 每代采样的邻域解数量

        # 初始解：随机选4个通道
        self.current_pos = random.sample(range(NUM_CHANNELS), 4)
        self.current_score, self.current_keff, self.current_ppf = self._evaluate(self.current_pos)

        # 全局最优
        self.g_best_pos = list(self.current_pos)
        self.g_best_score = self.current_score
        self.g_best_keff = self.current_keff
        self.g_best_ppf = self.current_ppf

        # 禁忌表：记录被禁忌的通道索引，以及禁忌剩余步数
        self.tabu_list = {}  # key: channel_idx, value: 剩余禁忌步数

        self.f = open('ts_history.csv', 'w', newline='', encoding='utf-8')
        self.writer = csv.writer(self.f)
        self.writer.writerow(["Generation", "Best_Score", "Best_Keff", "Best_PPF", "Best_Channels"])

    def _evaluate(self, pos):
        chosen = [valid_channels[i] for i in pos]
        keff, ppf, _ = evaluate(chosen)
        score = calc_score(keff, ppf)
        return score, keff, ppf

    def _generate_neighbors(self):
        """生成邻域：每次只替换当前解中的一个通道"""
        neighbors = []
        seen = set()
        for _ in range(self.neighbor_size):
            new_pos = list(self.current_pos)
            idx_to_change = random.randint(0, 3)
            # 从非当前解的通道中选一个替换
            candidates = [c for c in range(NUM_CHANNELS) if c not in new_pos]
            new_pos[idx_to_change] = random.choice(candidates)
            key = tuple(sorted(new_pos))
            if key not in seen:
                seen.add(key)
                neighbors.append(new_pos)
        return neighbors

    def _is_tabu(self, pos):
        """检查一个解是否被禁忌（只要有一个通道在禁忌表中就算禁忌）"""
        for ch in pos:
            if ch in self.tabu_list and self.tabu_list[ch] > 0:
                return True
        return False

    def optimize(self):
        for it in range(self.max_iter):
            neighbors = self._generate_neighbors()

            # 评估所有邻域解，并应用禁忌规则
            best_neighbor = None
            best_neighbor_score = -9999.0
            best_neighbor_keff = None
            best_neighbor_ppf = None

            for nbr in neighbors:
                score, keff, ppf = self._evaluate(nbr)

                # 藐视准则：如果禁忌解比全局最优还好，破例接受
                if self._is_tabu(nbr):
                    if score > self.g_best_score:
                        # 破例接受
                        pass
                    else:
                        continue  # 跳过被禁忌的普通解

                if score > best_neighbor_score:
                    best_neighbor = list(nbr)
                    best_neighbor_score = score
                    best_neighbor_keff = keff
                    best_neighbor_ppf = ppf

            if best_neighbor is None:
                # 如果所有邻域都被禁忌了，清空禁忌表
                self.tabu_list.clear()
                continue

            # 更新禁忌表：旧解中被替换掉的通道加入禁忌
            changed_channel = None
            for old_ch, new_ch in zip(self.current_pos, best_neighbor):
                if old_ch != new_ch:
                    changed_channel = old_ch
                    break
            if changed_channel is not None:
                self.tabu_list[changed_channel] = self.tabu_tenure

            # 禁忌表倒计时
            for ch in list(self.tabu_list.keys()):
                self.tabu_list[ch] -= 1
                if self.tabu_list[ch] <= 0:
                    del self.tabu_list[ch]

            # 移动到最优邻域解
            self.current_pos = best_neighbor
            self.current_score = best_neighbor_score
            self.current_keff = best_neighbor_keff
            self.current_ppf = best_neighbor_ppf

            # 更新全局最优
            if self.current_score > self.g_best_score:
                self.g_best_pos = list(self.current_pos)
                self.g_best_score = self.current_score
                self.g_best_keff = self.current_keff
                self.g_best_ppf = self.current_ppf

            # 记录
            ch_str = str([valid_channels[i] for i in self.g_best_pos])
            self.writer.writerow([it + 1, self.g_best_score, self.g_best_keff, self.g_best_ppf, ch_str])
            self.f.flush()
            print(f"Gen {it+1}: Keff={self.g_best_keff:.5f}, PPF={self.g_best_ppf:.4f}, Score={self.g_best_score:.5f}")

        self.f.close()


if __name__ == "__main__":
    ts = TabuSearch(max_iter=20, tabu_tenure=5, neighbor_size=20)
    ts.optimize()
    print(f"\n最优序列: {[valid_channels[i] for i in ts.g_best_pos]}")