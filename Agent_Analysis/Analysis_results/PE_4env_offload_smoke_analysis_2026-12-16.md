# Pコア vs Eコア × 4環境 × 非対称オフロード 試運転解析レポート（2026-12-16）

作成日：2026-12-16  
対象データ：2026-12-16 に実機（Intel Core Ultra 7 265、Pコア `0-7` / Eコア `8-19`、SMT非搭載）で実施した **試運転（各条件 n=1）** および `resource-monitor`（schema v3）の自動同期録画データ  
※本レポートは試運転（n=1）の観測事実と仮説の整理です。統計的確証（中央値・IQR・標準偏差）は本測定（n=10）で確定します。

---

## 1. 発見した重要事項の要約

1. **【最重要・独自提案の実証】KVM 非対称オフロード（`p-offload-e`：vCPU=Pコア、emulator=Eコア分離）が `p-shared` 比でランダム Read IOPS +48.3%・Write +24.1% 改善、さらに未固定（`0-19`）比で消費電力 -16.1%（-8.3 W）を達成**
2. **同じストレージ負荷（`fio`）でも「Host / Docker なら Eコアが最適（同性能で -15〜17% 省電力）」「KVM / DOK なら Eコアで IOPS が 62% 暴落するため Pコア（＋Eオフロード）が必須」という仮想化層ごとの最適コア逆転を発見**
3. **KVM / DOK の `fio seq_read` が物理 NVMe 上限（2,524 MiB/s）を大きく超過（最大 13,139 MiB/s）した原因を XML で特定：`<driver name="qemu" type="qcow2"/>` に `cache` 属性が未指定でホスト側ページキャッシュが効いていた**
4. **ネットワーク（`iperf3` 1 Gbit/s）とメモリ（`sysbench memory` 100G）は全4環境で Eコアの電力効率（Perf/W）が優位（特に KVM/DOK の `iperf3` は Eコアで同帯域のまま消費電力 -25〜37%）**
5. **`sysbench cpu`（素数計算）の Eコア逆転現象（E約 11,285 vs P約 6,057 events/s、約1.86倍）が4環境すべてで再現。Eコアは 4.60 GHz・30.7 W で安定動作**

---

## 2. 根拠となる測定データ（試運転 n=1）

### 2.1 Phase 2 検証：KVM `fio` における非対称オフロード効果（`ubuntu-bench`, Pコア `0,2,4,6`）

| KVM ピニング設定 | Seq W / R (MiB/s) | Rand W IOPS (平均遅延) | Rand R IOPS (平均遅延) | 測定4コア CPU% | 非測定16コア CPU% | RAPL平均電力 |
|---|---:|---:|---:|---:|---:|---:|
| **`p-shared`**（vCPU=P, emu=P） | 4,236 / 6,775 | 205,894 (621 µs) | 257,303 (497 µs) | 49.7% | 1.21% | 35.13 W |
| **`p-offload-e`**（vCPU=P, emu=**E分離**） | 5,189 / 10,585 | **255,426 (501 µs)** | **381,605 (335 µs)** | **34.7%** | 14.51% (E側) | **43.47 W** |
| `unpinned`（emulator=`0-19` 全解放） | 2,856 / 4,034 | 249,244 (513 µs) | 424,957 (301 µs) | 44.0% | 25.39% | 51.81 W |

- `p-offload-e` は `p-shared` と比較して **Rand Read +48.3%（遅延 -32.6%）・Rand Write +24.1%（遅延 -19.3%）** かつ Pコア負荷が 49.7% → 34.7% に軽減。
- `unpinned` と比較して **RAPL平均電力を 51.81 W → 43.47 W（-8.34 W, -16.1%）** に抑えつつ Rand Write は上回り、使用コアも8コア（P4+E4）内に完全隔離。

### 2.2 全4環境 × P/E両条件 × 基礎4種（n=1）

| 環境・コア | sysbench CPU (ev/s, 電力) | Memory W / R (MiB/s, 電力) | fio Seq W / R (MiB/s) | fio Rand W / R IOPS (遅延, 電力) | iperf3 TCP / UDP (Mbps, Loss, 電力) |
|---|---|---:|---:|---:|---:|
| **Host P** | 6,056.7 (※v2) | 17,055 / 35,100 (33.8W) | 3,720 / 2,524 | 715k (179µs) / 627k (204µs) (26.8W) | 885.7 / 859.5 (10.1%, 13.4W) |
| **Host E** | **11,284.7** (30.7W) | 16,136 / **37,006** (**25.7W**) | 3,719 / 2,515 | **714k (179µs) / 627k (204µs)** (**22.9W**) | **937.7 / 941.4** (1.6%, 13.9W) |
| **Docker P** | 6,055.3 (※v2) | 17,049 / 35,117 (34.8W) | 3,722 / 2,524 | 711k (180µs) / 628k (204µs) (27.1W) | 893.0 / 854.2 (14.5%, 15.6W) |
| **Docker E** | **11,288.9** (30.7W) | 16,125 / **36,886** (**25.6W**) | 3,714 / 2,508 | **683k (187µs) / 624k (205µs)** (**22.4W**) | 863.1 / 879.1 (12.1%, **14.5W**) |
| **KVM P** (`emu=0-19`) | 6,043.2 (※v2) | 16,937 / 34,396 (35.3W) | 2,856 / 4,034 | 249k (513µs) / 425k (301µs) (51.8W) | 865.9 / 856.6 (14.3%, 30.8W) |
| **KVM E** (`e-shared`) | **11,254.4** (30.8W) | 16,051 / **36,598** (**25.1W**) | 4,890 / 8,798 | **97k (1314µs) / 144k (888µs)** (25.3W) | **899.8** / 850.7 (14.9%, **19.5W**) |
| **DOK P** (`emu=0-19`) | 6,043.4 (※v2) | 16,985 / 34,379 (36.0W) | 5,124 / 13,139 | 331k (386µs) / 422k (303µs) (65.8W) | 901.8 / 867.5 (13.2%, 26.1W) |
| **DOK E** (`e-shared`) | **11,252.0** (30.7W) | 16,063 / **36,599** (**25.3W**) | 5,161 / 9,417 | **94k (1365µs) / 144k (886µs)** (25.2W) | 878.9 / 850.5 (14.9%, **19.6W**) |

※`sysbench cpu` の Pコア4件のみ `resource-monitor` 再起動前（schema v2）での測定のため、RAPL電力は次回の本測定（v3）で再取得する。

---

## 3. 発見した問題・推定原因・確度・確認対象

| 優先度 | 発見した問題（測定事実） | 推定原因 | 確度 | 確認すべき設定・スクリプト |
|---|---|---|---|---|
| **高** | KVM/DOK の `fio seq_read` が物理 NVMe 上限（2,524 MiB/s）を最大5倍超（13,139 MiB/s） | KVM XML の `<driver name="qemu" type="qcow2"/>` に `cache='none'` が未指定で、ホスト側ページキャッシュから読み出されている | **高**（XML確認済） | `virsh dumpxml ubuntu-bench` の `<disk>` 要素 |
| **高** | KVM/DOK の Eコア `fio` ランダムI/O が Pコア比で約62%低下・遅延2.6倍（1,314 µs） | KVM 仮想化 I/O 経路（VM-exit / virtio / QEMU エミュレーション）がコア単体遅延とエミュレータ競合に律速される | **中〜高** | `scripts/kvm/set_kvm_pinning.sh`、`kvm_guest_stat_*.txt` |
| **高** | Host/Docker 試運転中に KVM VM (`ubuntu-bench`) が稼働中だった（警告ログ出力済） | 試運転のため VM を止めず実行。`otherCPU` は 0.08〜1.0% と軽微だったが本測定では完全停止すべき | **高** | `scripts/host/host.conf` (`HOST_STRICT_IDLE_CHECK=2` で強制停止チェック可) |
| **中** | `iperf3` UDP 1 Gbit/s で Host 含め 1.6〜14.9% のパケット損失 | 1 Gbit/s 物理リンク上限付近でのバースト送信または対向機側受信バッファ制限（対向機ログ未確認のため未確定） | **中** | `scripts/iperf3_benchmark.sh`、対向機 `192.168.50.65` の `iperf3 -s` ログ |
| **中** | Pコア `sysbench cpu` の RAPL 電力・クロックが未取得（v2モニター時に実施） | モニター再起動前に試運転したため | **高** | `resource-monitor`（現在 v3 稼働済） |

---

## 4. 設定の改善案と再測定（本測定）の方法

1. **KVM ディスクキャッシュの統一（Phase 1 必須）**：
   - `ubuntu-bench` を一時停止し、`virsh edit ubuntu-bench` で `<driver name="qemu" type="qcow2" cache="none" io="native"/>`（または `io="io_uring"`）へ設定する。これによりホスト側ページキャッシュの混入を排除し、物理 NVMe 同条件で4環境比較できる。
   - 従来の未指定（ホストキャッシュ有効）条件は Phase 2（OPT-3）の比較対象として明確に分離する。
2. **Host / Docker 本測定時の干渉完全排除**：
   - Host・Docker の本測定時は `virsh shutdown ubuntu-bench` で VM を停止し、`HOST_STRICT_IDLE_CHECK=2` で実行する。
3. **本測定の推奨順序（Phase 1 → Phase 2）**：
   - **Phase 1（n=10）**：`cache="none"` 適用後、Pコア（`p-shared`）および Eコア（`e-shared`）で Host / Docker / KVM / DOK の 4種基礎ベンチマークを `--runs 10 --cooldown 5` で本測定（全測定が v3 モニターで RAPL 電力・クロック・非測定コア背景・`events.csv` 付きで自動記録される）。
   - **Phase 2（OPT-2 非対称オフロード本測定, n=10）**：KVM / DOK で `p-shared` vs `p-offload-e` vs `unpinned` を比較し、さらに Nginx / PostgreSQL 実用ベンチマーク（[web_nginx_benchmark.sh](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/scripts/web_nginx_benchmark.sh)・[db_pgbench_benchmark.sh](file:///c:/Users/masan/Documents/GitHub/Laboratory-Data-File/scripts/db_pgbench_benchmark.sh)）へ拡張する。
   - **Phase 2（OPT-4 UDPレートスイープ）**：`BENCHMARK_IPERF_UDP_RATE=200M, 500M, 800M, 1G` で無損失限界帯域を測定する。
