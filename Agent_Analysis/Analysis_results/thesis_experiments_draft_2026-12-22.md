# 卒業論文 実験・結果・考察章 ドラフト（2026-12-22版）

**研究テーマ**：サーバー仮想化技術とコンテナ技術の性能比較および最適化に関する研究  
**サブタイトル案**：ハイブリッドCPU（Pコア／Eコア）における4仮想化環境の性能・電力効率分析と非対称オフロード最適化  
**対象データ**：
- Phase 1 全4環境 × P/E両条件 × 基礎4種 × n=10：[n10_summary_2026-12-16.json](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/n10_summary_2026-12-16.json)
- Phase 2 OPT-2（DOK `p-offload-e`・KVM/DOK `iothreadpin(E)` 各 n=10）：[opt2_extended_2026-12-22.json](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/opt2_extended_2026-12-22.json)
- 生成図表（300dpi PNG / SVG）：`Agent_Analysis/Analysis_results/charts_2026-12-22/`

---

## 第4章 実験環境および測定手法

### 4.1 実験環境の構成
本研究では、性能重視の Pコア（Performance-core）8基と効率重視の Eコア（Efficiency-core）12基を搭載した Intel Core Ultra 7 265（計20コア／20スレッド、SMT非搭載）を実験ホストとして用いた。詳細なハードウェアおよびソフトウェア仕様を表4.1に示す。

| 項目 | 仕様（実測値） |
|---|---|
| CPU | Intel Core Ultra 7 265（Pコア 0–7、Eコア 8–19、L2 36 MiB、L3 30 MiB、SMT=0） |
| マザーボード / BIOS | ASUSTeK PRIME B860M-A WIFI / BIOS 9005（2026-02-06） |
| メモリ / Swap | 実効 14 GiB（搭載 16 GB）、Swap 4.0 GiB（KVMゲストは固定 4 GiB、Swap 0 B） |
| ストレージ | KINGSTON OM8PGP41024Q-A0（953.9 GiB、PCIe NVMe DRAM-less、ext4 on LVM） |
| ネットワーク | Realtek RTL8125 2.5GbE（`eno1`, 2500 Mb/s Full, MTU 1500）、対向機 192.168.50.65 |
| OS / カーネル | Ubuntu 26.04.1 LTS（Host: 7.0.0-44-generic / KVM: 7.0.0-48-generic） |
| 仮想化基盤 | QEMU 10.2.1 / libvirt 12.0.0 / Docker 29.8.2(Host)・29.9.2(KVM) |
| 測定ツール | sysbench 1.0.20 / fio-3.41 / iperf 3.20 / Python 3.14.4（4環境完全統一） |

比較対象は同一ホスト上の **Host（ベアメタル）・Docker（Host上コンテナ）・KVM（4 vCPU仮想マシン）・DOK（KVM上Docker）** の4環境とし、Docker と DOK には `docker save` / `docker load` により同一イメージ（`ubuntu-benchmark:26.04`, `sha256:0eaddf5e...`）を配布した。KVM 仮想ディスクには `cache="none" io="native"` を明示指定してホスト側ページキャッシュの混入を排除し、Host・Docker 測定時には KVM 仮想マシンを完全停止した。

### 4.2 1Hz 同期リソース監視と測定品質保証
従来の単発スナップショットでは測定中の消費電力・クロック・外部干渉を把握できないため、Python 標準ライブラリのみで動作する軽量1Hz監視ツール（`resource-monitor` schema v3）を開発した。測定スクリプトと HTTP API（`/api/recording/start`, `/mark`, `/stop`）で自動連携し、①対象プロセス名および子プロセスの動的追跡、②モニター自身のCPU負荷分離、③測定用4コアと非測定16コア（`other_cpus_avg_usage_percent`）の直接分離計測、④RAPL（`package-0`）区間平均電力の同時記録を実現した。全36セット（計360試行）の測定において欠測間隔はすべて **0回**、外部背景負荷は **0.06%〜0.85%**（意図的オフロード時を除く）、メモリベンチマーク中の `pgmajfault` は **0.0/s** であり、高い再現性を確保した。

---

## 第5章 実験結果および考察

### 5.1 CPU・メモリ性能と電力効率（図1）
![図1](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig01_cpu_memory_pe_perf_per_watt.png)

1. **`sysbench cpu`（素数計算、4スレッド、60秒、n=10）**：
   - 仮想化オーバーヘッドは同一コア種別内で極めて小さく、Pコア・Eコアともに Host 比 **99.7%〜100.0%**（KVM/DOK の低下は -0.26% 以内）であった。
   - コア種別間では、Eコア（4.60 GHz、30.2〜30.9 W）が **11,265〜11,297 events/s** を記録し、Pコア（5.09 GHz、41.3〜42.0 W）の **6,043〜6,059 events/s** に対し **約1.86倍の処理量** と **約2.55倍の電力効率（365〜374 vs 144〜146 events/s/W）** を示した。
   - なお、`Host E` の第3試行のみ一時的なクロック低下に伴い 8,481 events/s へ低下した（他9回は 11,282〜11,312 events/s）。この結果から、外れ値を自動削除せず中央値で評価する設計と、実行中クロックの1Hz記録の有効性が確認された。
2. **`sysbench memory`（総転送量 100G、block-size 256M、n=10）**：
   - 全4環境で仮想化による帯域低下は 1.2% 以内に収まった。
   - Eコアは Pコア比で Write が約 -6.3% 低下する一方、Read は約 **+4.8% 高速（36,636〜37,014 vs 34,889〜35,557 MiB/s）** となり、RAPL消費電力も **37.3〜37.5 W → 25.3〜25.6 W（約 -32%）** へ大幅減少したため、Read 電力効率は **+53% 向上（約 1,447 vs 945 MiB/s/W）** した。

### 5.2 ストレージ性能における「仮想化層ごとの最適コア逆転」（図2）
![図2](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig02_fio_4env_pe_p99_efficiency.png)

`cache="none" io="native"` で統一した `fio`（n=10）では、**同じストレージI/O負荷であっても仮想化層によって最適なコア種別が逆転する**という極めて重要な知見が得られた。

- **Host・Docker（ネイティブ NVMe I/O）→ Eコアが最適**：Host の Random Read 中央値は Pコア 628,238 IOPS（p99 618 µs, 25.53 W）に対し Eコア 628,215 IOPS（p99 610 µs, 20.87 W）と性能が完全同等（差 0.004%）のまま **消費電力を -18.3% 削減し、電力効率（IOPS/W）を +22.3% 向上** させた。Docker でも同様に 628,773 vs 628,491 IOPS で -17.9% 省電力となった。
- **KVM・DOK（仮想化 I/O）→ Eコアでは大幅に劣化**：`p-shared`（Pコア4基共有）の段階で Host 比 38.9%（244,649 IOPS、p99 1,974 µs）へ低下し、`e-shared`（Eコア4基共有）ではさらに 209,728 IOPS・**p99 3,228 µs**（Host 比 5.2倍のテール遅延悪化）へ劣化した。これは virtio-blk / VM-exit / QEMU 完了割り込み処理が CPU 単体遅延とエミュレータ競合の影響を強く受けるためと考えられる。

### 5.3 独自提案「ハイブリッドCPU非対称オフロードおよびEコア専用IOThread分離」の効果（図3）
![図3](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig03_asymmetric_offload_iothread.png)

前節で判明した KVM・DOK のランダムI/Oボトルネックを解消するため、ハイブリッドCPUの異種コア構造を活かした **2段階の非対称オフロード構成** を提案・検証した（各 n=10）。

| 環境・チューニング構成 | Rand Write IOPS 中央値±SD（p99） | Rand Read IOPS 中央値±SD（p99） | RAPL 電力 | Rand Read 電力効率 |
|---|---:|---:|---:|---:|
| KVM `e-shared`（vCPU=E, emu=E） | 211,033 ± 5,461（2,343 µs） | 209,728 ± 8,805（3,228 µs） | 21.52 W | 9,746 IOPS/W |
| KVM `p-shared`（vCPU=P, emu=P） | 257,136 ± 2,216（999 µs） | 244,649 ± 18,465（1,974 µs） | 29.75 W | 8,223 IOPS/W |
| KVM `p-offload-e`（vCPU=P, **emu=E**） | 373,064 ± 2,322（537 µs） | 409,410 ± 965（528 µs） | 35.11 W | 11,661 IOPS/W |
| **KVM `p-offload-e + IOThread(E)`** | **406,687 ± 2,269（522 µs）** | **447,079 ± 1,974（463 µs）** | **34.67 W** | **12,895 IOPS/W** |
| DOK `p-shared`（vCPU=P, emu=P） | 254,943 ± 1,482（995 µs） | 238,795 ± 3,674（2,073 µs） | 29.84 W | 8,003 IOPS/W |
| DOK `p-offload-e`（vCPU=P, **emu=E**） | 370,727 ± 2,104（532 µs） | 409,893 ± 1,176（528 µs） | 32.64 W | 12,558 IOPS/W |
| **DOK `p-offload-e + IOThread(E)`** | **404,786 ± 2,703（541 µs）** | **446,264 ± 1,732（461 µs）** | **35.31 W** | **12,638 IOPS/W** |

- **第1段階（`p-offload-e`）**：エミュレータのみを Eコアへ分離することで、KVM・DOK ともに `p-shared` 比で **Rand Read +67.3%〜+71.7%・p99 遅延 -73%〜-75%** へ劇的に改善した。
- **第2段階（`+ IOThread(E)`）**：さらに仮想ディスク専用の IOThread を Eコアへ割り当てることで、**KVM では Rand Read +82.7%（447,079 IOPS）・Rand Write +58.2%（406,687 IOPS）・p99 遅延 -76.5%（463 µs）**、**DOK では Rand Read +86.9%（446,264 IOPS）・Rand Write +58.8%（404,786 IOPS）・p99 遅延 -77.8%（461 µs）** を達成した。
- **電力効率と二重仮想化の相殺**：消費電力は `p-offload-e` 単体とほぼ同等（34.67〜35.31 W）でありながら IOPS がさらに伸びたため、**電力効率（IOPS/W）は `p-shared` 比 +56.8%〜+57.9% 向上し、`e-shared` すら大きく上回る全 KVM/DOK 条件中最高値**となった。また、最適化後の DOK（446.3k IOPS）は KVM（447.1k IOPS）と 0.2% 差に収まり、**適切な非対称オフロードを施せば KVM 上の Docker（DOK）でも I/O 追加オーバーヘッドを事実上ゼロに抑えられる**ことを実証した。

### 5.4 ネットワーク性能と最適化実験（OPT-4：bridge vs host ＆ UDP レートスイープ）（図4・図5）
![図4](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig04_iperf3_4env_pe_loss_power.png)
![図5](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig05_opt4_network_host_bridge_udp_sweep.png)

- **Phase 1（1 Gbit/s LAN, n=10）**：TCP 通信では Host・Docker が 936.5〜940.5 Mbps（P/E 同等）、KVM・DOK が 885.1〜902.2 Mbps となった。特に **Host E は 939.6 ± 1.1 Mbps・UDP 損失 1.49%・12.77 W** で全条件中最安定かつ最省電力であった。KVM・DOK でも Eコアは TCP 帯域を維持したまま **消費電力を -32% 削減（26.1〜26.4 W → 17.8〜17.9 W）** した。
- **OPT-4 Part A（Docker / DOK `--network bridge` vs `--network host`, n=5, `--get-server-output` 同梱）**：
  - **Docker（Host 上）**：`--network host` へ切り替えることで UDP 1G 損失率が **5.70% → 1.55%（Pコア）・5.66% → 1.30%（Eコア）へ約77%削減**され、ジッターも **0.022 ms → 0.011 ms へ半減**、RAPL消費電力も **13.26 W → 12.65 W（Eコア）** へ減少してベアメタル Host と完全同等になった。これにより、Docker の UDP 損失要因はコンテナ隔離ではなく仮想ブリッジ（`docker0` / `veth` / NAT）にあることが実証された。
  - **DOK（KVM 上）**：`--network host` にしても UDP 1G 損失率は 5.64% → 6.13%（Pコア）・5.63% → 5.84%（Eコア）と改善しなかった。これは、DOK の損失支配要因が内側の Docker ブリッジではなく **外側の KVM `virbr0` NAT / `virtio-net` 経路** にあることを示している。
- **OPT-4 Part B（UDP 目標送信レートスイープ 200M / 500M / 800M / 1G, n=3, 計144試行）**：
  - **200M〜800M** の範囲では、Host・Docker・KVM・DOK および P/E コアを問わず全12構成で損失率が **0.20%〜1.50%** に収まり、環境差・コア差はほぼ見られなかった（800 Mbps 以下は KVM/DOK ＋ Eコアでも安定運用可能）。
  - **1G（1,000 Mbps）** 到達時にのみ、Host（1.06〜2.04%）および Docker-host（1.52〜1.56%）と、仮想ブリッジ／NAT 経路を持つ Docker-bridge・KVM・DOK（**5.42%〜6.16%**）の間で鮮明な二極化が生じた。送信側実測レート（`sent_mbps`）を確認すると、物理 NIC へ直接送信する Host・Docker-host は TX キューのバックプレッシャにより **956.5 Mbps** へ自動的に送信抑制されていたのに対し、仮想 NIC（`veth` / `virtio-net`）を経由する Docker-bridge・KVM・DOK は **999.97〜999.99 Mbps** をそのまま投入し切っていた。物理 1 GbE 経路の L4 実効受信上限（約 943 Mbps）との差分 `(1000 − 943) / 1000 ≒ 5.7%` が仮想ブリッジ／NAT の物理出口で構造的にドロップしていることが定量的に裏付けられた。

### 5.5 実用サーバーベンチマークによる検証（Phase 3：Nginx + `wrk` ／ PostgreSQL 18 + `pgbench`）（図6・図7）
![図6](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig06_phase3_nginx_4env_pe_power.png)
![図7](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/Agent_Analysis/Analysis_results/charts_2026-12-22/fig07_phase3_postgres_4env_offload_power.png)

合成ベンチマーク（特に `sysbench cpu` で見られた Eコア 1.86倍傾向）が実アプリケーション負荷でも成立するか、および提案構成 `p-offload-e + IOThread(E)` が実用データベースのトランザクション処理でも有効かを検証するため、外部負荷生成機（WSL2 `wrk 4.1.0` / `pgbench 18.7`）から 1 GbE LAN 経由で全4環境×13構成（各 n=5、全26監視記録 `missed=0`）を測定した。全環境で完全同一バイナリ（`nginx 1.28.3`, `PostgreSQL 18.7`, `ubuntu-bench-apps:26.04`）と同一設定（Nginx 4 worker・64B静的配信、PostgreSQL `scale=50`・`shared_buffers=1GB`・`fsync=on`・`synchronous_commit=on`）を用いた。

#### (1) Nginx + `wrk`（64B静的応答・4ワーカー・`c=16` / `c=128`, n=5）

| 環境・構成 | `c=16` req/s（p99 / 電力） | `c=128` req/s（SD） | `c=128` p99 | `c=128` RAPL 電力 | `c=128` 電力効率 |
|---|---:|---:|---:|---:|---:|
| Host P | 56,825（0.507 ms / 21.20 W） | 195,789 ± 11,695 | 34.21 ms | 29.73 W | 6,586 req/s/W |
| **Host E** | **62,045（0.429 ms / 17.04 W）** | 196,686 ± 4,214 | 45.61 ms | **22.01 W** | **8,936 req/s/W** |
| Docker-bridge P | 49,023（0.575 ms / 22.28 W） | 190,502 ± 3,611 | 44.00 ms | 33.70 W | 5,653 req/s/W |
| Docker-bridge E | 60,857（0.449 ms / 18.23 W） | 190,340 ± 2,957 | 88.56 ms | 24.83 W | 7,666 req/s/W |
| Docker-host P | 55,577（0.523 ms / 22.67 W） | 194,401 ± 4,693 | 36.38 ms | 32.69 W | 5,947 req/s/W |
| **Docker-host E** | 61,002（0.438 ms / 17.70 W） | **198,987 ± 4,485** | 51.41 ms | 23.47 W | **8,478 req/s/W** |
| KVM `p-shared` | 62,767（0.451 ms / 45.07 W） | 209,104 ± 11,636 | 39.21 ms | 52.84 W | 3,957 req/s/W |
| **KVM `e-shared`** | 57,379（0.475 ms / 25.73 W） | 183,188 ± 6,136 | **5.73 ms** | **27.71 W** | **6,611 req/s/W** |
| **KVM `p-offload-e`** | 60,428（0.483 ms / 50.92 W） | **212,665 ± 7,793** | 34.83 ms | 58.69 W | 3,624 req/s/W |
| DOK-bridge `p-shared` | 62,782（0.435 ms / 47.35 W） | 198,005 ± 4,737 | 16.19 ms | 56.08 W | 3,531 req/s/W |
| DOK-bridge `e-shared` | 54,383（0.513 ms / 26.49 W） | 154,692 ± 7,878 | **2.06 ms** | 27.86 W | 5,552 req/s/W |
| DOK-bridge `p-offload-e` | 61,299（0.495 ms / 53.57 W） | 200,749 ± 3,961 | 28.80 ms | 60.75 W | 3,305 req/s/W |
| **DOK-host `p-offload-e`** | 61,104（0.484 ms / 54.38 W） | **210,311 ± 14,351** | 39.47 ms | 59.63 W | 3,527 req/s/W |

#### (2) PostgreSQL 18 + `pgbench`（`scale=50`, `c=32`, `-j 4`, `fsync=on`, n=5）

| 環境・構成 | `select-only` TPS（p99 / 電力 / 効率） | `tpcb-like` TPS（SD） | `tpcb-like` p99 | `tpcb-like` 電力 | `tpcb-like` 電力効率 |
|---|---:|---:|---:|---:|---:|
| **Host P** | **107,768**（**0.508 ms** / 33.93 W / 3,176） | 9,368 ± 255 | 6.80 ms | 30.08 W | 311 TPS/W |
| **Host E** | 96,000（0.601 ms / **24.10 W** / **3,983**） | 9,001 ± 309 | 7.02 ms | **22.63 W** | **398 TPS/W** |
| Docker-bridge P | 100,880（0.551 ms / 36.11 W / 2,794） | **9,467 ± 218** | **6.73 ms** | 31.63 W | 299 TPS/W |
| Docker-bridge E | 95,075（0.595 ms / 25.62 W / 3,711） | 9,079 ± 274 | 6.92 ms | 23.75 W | 382 TPS/W |
| Docker-host P | 103,239（0.535 ms / 34.68 W / 2,977） | 9,430 ± 275 | 6.79 ms | 30.85 W | 306 TPS/W |
| **Docker-host E** | 98,503（0.578 ms / 24.76 W / **3,978**） | 9,067 ± 254 | 7.13 ms | **22.66 W** | **400 TPS/W** |
| KVM `p-shared` | 92,723（0.587 ms / 53.47 W / 1,734） | 7,925 ± 107 | 8.22 ms | 51.95 W | 153 TPS/W |
| KVM `e-shared` | 77,699（0.703 ms / 27.73 W / 2,802） | 6,695 ± 28 | 9.59 ms | 27.82 W | 241 TPS/W |
| **KVM `p-offload-e + IOE`** | **99,202**（0.539 ms / 58.23 W / 1,704） | **9,016 ± 224（+13.8%）** | **7.21 ms** | 58.40 W | 154 TPS/W |
| DOK-bridge `p-shared` | 89,214（0.607 ms / 54.27 W / 1,644） | 7,642 ± 73 | 8.38 ms | 52.10 W | 147 TPS/W |
| DOK-bridge `e-shared` | 73,197（0.791 ms / 27.69 W / 2,644） | 6,310 ± 71 | 10.12 ms | 27.74 W | 228 TPS/W |
| **DOK-bridge `p-offload-e + IOE`** | **98,472**（0.540 ms / 58.77 W / 1,676） | **8,979 ± 243（+17.5%）** | **7.13 ms** | 58.53 W | 153 TPS/W |
| **DOK-host `p-offload-e + IOE`** | **98,225**（0.541 ms / 59.44 W / 1,653） | **9,003 ± 265（+17.8%）** | **7.13 ms** | 58.80 W | 153 TPS/W |

#### (3) Phase 3 から得られた3つの核心的知見
1. **合成ベンチ（`sysbench cpu`）と実用DB（PostgreSQL 18）における P/E 優劣の完全逆転**：
   - `sysbench cpu` では Eコアが Pコアの 1.86倍であったのに対し、実SQLを処理する **PostgreSQL `select-only` では全4環境で Pコアが Eコアを +12.3%（Host）〜 +21.9%（DOK）上回った**。L1iキャッシュに収まる単純な除算ループとは異なり、実データベースの構文解析・プランナ・B-tree走査・ロック競合・カーネルシステムコールでは Pコアの高 IPC・高クロック・大容量キャッシュが明確に優位であることを実証した。
2. **提案構成 `p-offload-e + IOThread(E)` の実用 OLTP データベースでの有効性実証**：
   - WAL `fsync=on` を伴う実用読み書きトランザクション（`tpcb-like`）において、提案構成は `p-shared` 比で **KVM を +13.8%（7,925 → 9,016 TPS, p99 -12.2%）、DOK を +17.5〜+17.8%（7,642 → 8,979〜9,003 TPS, p99 -14.9%）引き上げ、ベアメタル Host P（9,368 TPS）の約 96% まで回復**させた。また、最適化後の DOK（9,003 TPS）は KVM（9,016 TPS）と **0.15% 差** に収まり、ストレージ `fio` に続き実用 DB でも二重仮想化オーバーヘッドの相殺を実証した。
3. **完全仮想化の「電力効率の崖」とコンテナ＋Eコアの圧倒的省電力優位**：
   - 同等の Web（約 200k req/s）や OLTP DB（約 9,000 TPS）を処理する際、KVM/DOK（Pコア系）は VM Exit・`virtio-net`・`virtio-blk` 処理により CPU 使用率が 88〜95% まで張り付き **52〜61 W** を消費する一方、Host / Docker（Eコア）は **22〜24 W（2.4〜2.6分の1）** で同等スループットを達成した。電力効率は **`Docker-host E` が OLTP DB で 400 TPS/W（KVM `p-offload-e` の 2.6倍）・Nginx で 8,478 req/s/W（同 2.3倍）** と全仮想化構成中最高を記録した。一方、VM 隔離が必須な環境では、**絶対性能重視なら `p-offload-e + IOThread(E)`、省電力重視なら `e-shared`（KVM 消費電力 -52%・TPS/W +56%）** という明確なトレードオフ軸が確立された。

---

## 第6章 まとめ（用途別最適配置マトリクスと今後の課題）

基礎4負荷（n=10）、非対称オフロード・IOThread 検証（n=10）、ネットワーク最適化実験（OPT-4）、および実用サーバーベンチマーク（Phase 3：Nginx + `wrk` / PostgreSQL 18 + `pgbench`, n=5）の全実測結果から導出した、ハイブリッドCPU上の仮想化環境における最終的な用途別最適配置マトリクスを表6.1に示す。

| 用途カテゴリ | 推奨仮想化層・コア配置 | 主な根拠（実測値） |
|---|---|---|
| **ネイティブ高IOPSストレージ** | **Host / Docker ＋ Eコア固定** | Pコアと 628k IOPS・p99 610µs が完全同等のまま **-18% 省電力（IOPS/W +22%）** |
| **仮想マシン／VM上コンテナのI/O処理** | **KVM / DOK ＋ `p-offload-e + IOThread(E)`** | `p-shared` 比 **Rand R +83〜87%・p99 -77%・IOPS/W +57%**。DOK追加遅延も 0.2% 未満 |
| **メモリ帯域主体（Read重視・省電力）** | **全4環境とも Eコア固定** | Read +4.8% 高速かつ **-32% 省電力（Read 電力効率 +53%）** |
| **1 Gbit/s 高負荷ネットワーク（Docker）** | **Docker `--network host` ＋ Eコア固定** | `bridge` 比 **UDP 損失 -77%（5.66%→1.30%）・ジッター半減・12.65 W** で Host E と同等 |
| **中〜高帯域ネットワーク（≦800 Mbps）** | **全4環境とも Eコア固定** | 200M〜800M で全環境損失 ≦1.5%。KVM/DOK でも **-32% 省電力** |
| **実用Webサーバー（省電力・高効率重視）** | **Host / Docker `--network host` ＋ Eコア固定** | `c=128` で 197〜199k req/s を **22.0〜23.5 W（8,478〜8,936 req/s/W）** で処理。`c=16` も Pコア比 +9〜24% 高速 |
| **実用Webサーバー（VM隔離・高並列低遅延）** | **KVM / DOK-host ＋ `p-offload-e`**（省電力なら `e-shared`） | `p-offload-e` が **210〜213k req/s** で最高スループット。`e-shared` は **27.7 W（-53% 電力）**・p99 **5.73 ms** |
| **実用OLTP DB（性能重視・ネイティブ/コンテナ）** | **Host / Docker `--network host` ＋ Pコア固定** | `select-only` で **Pコアが Eコアを +12.3% 上回る逆転**（107.8k vs 96.0k TPS, p99 0.51 ms） |
| **実用OLTP DB（省電力重視・ネイティブ/コンテナ）** | **Docker `--network host` / Host ＋ Eコア固定** | `tpcb-like` で Pコア比 96% の 9,067 TPS を **22.66 W（400 TPS/W, +28〜31% 効率）** で達成 |
| **実用OLTP DB（VM隔離が必須の環境）** | **KVM / DOK ＋ `p-offload-e + IOThread(E)`** | `tpcb-like` で **`p-shared` 比 +13.8%（KVM）/+17.8%（DOK）** 向上し **Host P の 96%（9,003〜9,016 TPS）** に到達。DOK 差 0.15% |
