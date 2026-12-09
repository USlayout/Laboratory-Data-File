# PCore sysbench memory 解析（2026-12-09）

## 結論

- **背景録画の山が9個の候補環境：Host（確度：中）**。4録画の全論理CPU使用率合計を1秒単位で集計し、合計100%を超える連続区間を山の代理指標として数えるとHost=9区間、Docker=39、KVM=25、DOK=24でした。閾値の変更やグラフの山の定義によって数は変わるため、グラフ画像がない現状では確定とはしません。
- **対応関係に大きな不確実性があります。** Host録画は16:16:39–16:32:28 JST。一方HostのJSON作成時刻は16:42:44以降で、録画が測定と重なっていません。従って9区間を「10回のbenchmarkのうち1回が背景録画から欠落」と直接結び付ける根拠は確認できません。
- 4環境すべてのJSONにread/write各10サンプルがあり、`SYSBENCH_MEMORY_TOTAL_SIZE=100G`もmetadataに記録されています。raw dataの編集・再計算は行っていません。

## 測定値

JSON各ファイルの10測定平均を環境内で平均し、10個のrun平均値から算出。標準偏差はrun間の標本標準偏差です。単位はMiB/s。

| 環境 | Read 平均 | 中央値 | 標準偏差 | Host比 | Write 平均 | 中央値 | 標準偏差 | Host比 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Host | 35,226.72 | 35,221.49 | 49.43 | 100.00% | 17,114.07 | 17,111.79 | 11.63 | 100.00% |
| Docker | 35,246.11 | 35,266.63 | 69.84 | 100.06% | 17,103.00 | 17,105.36 | 13.73 | 99.94% |
| KVM | 35,537.60 | 35,519.19 | 48.44 | 100.88% | 17,063.83 | 17,058.04 | 26.52 | 99.71% |
| DOK (Docker On KVM) | 35,336.13 | 35,363.24 | 135.79 | 100.31% | 17,059.47 | 17,057.22 | 17.02 | 99.68% |

全ての環境で極端な低下は見られません。ReadはKVMがHost比+0.88%で最大、WriteはHostが最大です。差は小さく、実行条件や測定誤差を考慮した優劣の断定はできません。DOK Readのrun間標準偏差は他より大きいものの、平均比で約0.38%です。

## 背景録画の確認

| 録画 | JST開始–終了 | サンプル | 1秒サンプルのCPU合計>100%の連続区間数 |
|---|---|---:|---:|
| Host | 16:16:39–16:32:28 | 949 | 9 |
| Docker | 17:30:36–17:47:25 | 1,008 | 39 |
| KVM | 18:09:32–18:27:15 | 1,063 | 25 |
| DOK | 18:34:52–18:51:51 | 1,018 | 24 |

区間数は `cpus.csv` の各時刻における全論理CPUの`usage_percent`合計を作り、100%超の連続サンプルをまとめた診断用カウントです。実際のグラフ生成処理に使われる山の定義は確認できておらず、録画metadataの`target_processes`は空、`background_status`は`target_pids_not_set`です。metadataの説明上、背景CPU推定値は算出されていません。従ってこの区間数はグラフを再現した値ではありません。

録画は各々949–1,063サンプルで欠測intervalも0です。録画ファイルに欠測・停止による1サンプル欠落は見つかりませんでした。Hostの録画時間がHost JSON作成時刻より前に終わることが、山数を測定回数に対応づけられない主な理由です。他環境もbenchmark JSONの時刻表記と録画時刻の整合を再確認してください（PowerShellの日時表示がローカル時刻に変換される可能性があるため、ISO文字列の生値で比較する必要があります）。

## 設定・スクリプトの確認

ユーザー指定の `D:/Laboratory-Data-File/scripts/sysbench_memory_benchmark.sh`（指示書ではなく、解析対象として提供されたスクリプト）を確認しました。

- `sysbench_memory_benchmark.sh` 2–3行: block size既定値256M、scope既定値local。
- 同 13–23行: runループ、writeを実行。memory block size/scope/total size、threads、time=0を渡す。
- 同 26–35行: 同条件でreadを実行。
- `common.sh` 22–23行: `SYSBENCH_THREADS`未指定時は`nproc`。
- 同 27–30行: CPU cores指定時だけ`taskset`でaffinityを設定。
- 同 310–321行: metadataへthreads・実行回数・Memory sizeを記録。
- 各JSONのmetadataはCPU threads=4、affinity=0,2,4,6、Memory size=100G、実行回数=10。read/writeとも10値を収録。

スクリプトには明白な反復回数の欠落は見つかりません。ただし`--memory-scope=local`はNUMA環境でメモリ配置の影響を受けうるため、4環境間で実効NUMA構成が揃っているか確認が必要です。100Gが搭載メモリ量を大きく超える場合のswap/overcommit等は測定時のmemory/swapログがなく不明です。録画metadataのmemory_total_bytesは約15.18GBを示すため、100Gベンチマーク時のメモリ確保・swap挙動を別途確認してください。現時点で100Gが実際に全量物理RAMに常駐したとは言えません。

## 問題、原因仮説、確度

1. **背景録画の山が9個に見える（優先度：高）**
   - 観測事実: Host録画の簡易CPU区間数が9。他環境は同じ方法で24–39。Host録画metadataはtarget PID未設定。
   - 仮説: Hostの録画区間がbenchmarkの10試行すべてを覆わず、背景負荷の山が1つ分記録されなかった可能性。
   - 確度: 低〜中。Host録画とHost benchmarkの時刻が重複しないため因果・対象環境とも確定できない。ユーザーの「1環境だけ9個」という観察とはHostが最も一致するが、同じグラフ定義による照合が必要。
   - 確認先: Host `metadata.json` started/stopped、Host 10 JSONの`created`、各録画`summary.csv`・`cpus.csv`。
2. **背景CPUが推定されていない（優先度：高）**
   - 観測事実: 全録画でtarget_processes空、`target_pids_not_set`。
   - 仮説: 監視時にbenchmark PIDを対象として指定しなかったため、背景分とbenchmark分を分離できていない。
   - 確度: 高（記録metadataの仕様説明に基づく）。
3. **100Gでのメモリ圧力／スワップの可能性（優先度：中）**
   - 観測事実: JSONは100Gを記録。録画metadataのmemory_total_bytesは約15.18GB。
   - 仮説: 実効メモリと測定scope次第でswap、OOM、メモリ回収の影響を受けた可能性。
   - 確度: 低。benchmark実行中のswap/page fault/oomログがなく、実際の発生は不明。

## 改善案と再測定

1. Hostの測定開始前に録画を開始し、10回×read/write全実行を終えた後に録画を止める。開始・終了時刻とrun番号を同じ時計(JST/ISO 8601)でログ化する。
2. 監視ツールでbenchmark PID（必要なら子PIDも）を追跡対象に設定し、対象CPUと背景CPUを別系列にする。対象PIDが変わる実行方式の場合、親子PID選択の仕様を事前確認する。
3. グラフの「山」を定義（例: benchmark PIDのCPU使用率が基準を超えた連続区間）し、同じ閾値・集計間隔を4環境に適用する。解析時は録画区間と各JSONのrun開始・終了時刻を対応づける。
4. 100G実行中はMemAvailable、swap使用量、major page fault、OOMイベントを記録する。100Gを維持するなら、各環境のguest/container/hostでメモリ上限、NUMA node、swap構成を記録する。
5. `--memory-scope=local`とCPU affinity (0,2,4,6)が全環境で同じ物理P-core/NUMA配置を指すか確認。4環境のCPU pinningとメモリ割当を揃え、各runの設定metadataへ残す。
6. 山数の原因確認のため、まずHostを録画とbenchmarkを時刻同期して10×10再測定。次に4環境を同一手順で再測定し、背景録画も測定区間に限定して比較する。

## 不明点

- 録画ファイルに対応する元グラフ画像、グラフの縦軸/系列/山判定条件はディレクトリ内で確認できません。
- benchmark実行中のメモリ量、swap、page fault、OOM、NUMA配置は確認できません。
- 監視録画と各runの正確な開始・終了の紐付けは記録されていません。

## 参照ファイル

- `Agent_Analysis/PCore/20261209/sysbench_memory_benchmark_{Host,Docker,KVM,DOK}-*.json`（各10件）
- `Agent_Analysis/PCore/20261209/recording-*/metadata.json`, `summary.csv`, `cpus.csv`, `processes.csv`
- `scripts/sysbench_memory_benchmark.sh`
- `scripts/common.sh`
