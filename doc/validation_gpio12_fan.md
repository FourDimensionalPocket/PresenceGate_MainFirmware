# GPIO12ファン制御の検証

更新日: 2026-12-14

## 対象と動作

D-077 / R-077 / T-032。BCM GPIO12（物理32番）は起動時Low、初回GIFフレーム表示後のvideo移行でHigh。押下による再生終了要求、無操作復帰、GIFエラー、制御異常、アプリ終了時にLowを指示する。閉動作中に動画の最終画が残っても、終了要求後はファンを再開しない。GPIOのdisable/releaseもLowを試みる。

GPIOControllerだけが実ピンを所有する。Runtimeはfan効果をGPIOワーカーへ転送。デモ・simulateでは実GPIOを使用しない。既存GPIO23/22/0とエンコーダーの動作は維持する。

## 検証コマンドと結果

Pi上のプロジェクトルートで、既存の/home/kokubo/.venvs/presencegate/bin/python -Bを使用。

~~~sh
QT_QPA_PLATFORM=offscreen /home/kokubo/.venvs/presencegate/bin/python -B -m unittest discover -s test -p test_fan.py
/home/kokubo/.venvs/presencegate/bin/python -B -m unittest discover -s test -p test_workers.py
/home/kokubo/.venvs/presencegate/bin/python -B -m unittest discover -s test -p test_integration_core.py
QT_QPA_PLATFORM=offscreen /home/kokubo/.venvs/presencegate/bin/python -B -m unittest discover -s test -p test_runtime_smoke.py
~~~

- fan 11件成功: 起動Low、準備中Low、初回フレーム後High、閉開始前Low、開動作中の終了/再生エラーLow、制御異常Low、60秒無操作復帰Low、終了後の遅延preparedで再ONしないこと、解放前Low、解放失敗でも全ピン解放継続、書込失敗でもモーター無効化を試みること、Runtimeへのfan転送と送信失敗時のfaultを確認。
- workers 9件、integration_core 24件、runtime_smoke 3件も成功。合計47件成功。runtime_smokeは22.393秒。
- 追加fan試験の初回はRuntimeの画面スタブ不足で1件エラー。テストスタブへupdateを追加後、11件すべて成功。
- test_workersの解放対象ピン数はファン追加で6から7へ更新。
- 形式検査: git diff --check -- presence_gate test/test_fan.py test/test_workers.py 成功。

## 未確認事項

全試験はFakeGPIOまたはsimulated_gpioであり、実GPIOのclaim/通電・実ファン回転・電圧測定・配線確認はしていない。稼働中アプリの終了/再起動も未実施。次回アプリ再起動時に新しいGPIO12制御を使用する。T-033で利用者が起動・動画中送風・終了/異常時停止を確認する。

電源断・SIGKILL・OS障害・実GPIO書込失敗後の出力をソフトだけで保証しない。デモでは実ファンは動作しない。既存の未コミット変更を保持し、コミット・push・依存追加はしていない。

## 実機試験の中断（2026-12-14）

利用者が扉閉・他GPIOツール停止・目視可能と確認した後、PID2346をSIGINTで終了し、実GPIO/実APIの検証を開始した。検証は入力イベントを注入する既存手順を基に、動画10秒・GPIO12のclaim/write直後readbackを記録するscripts/validate_fan_hardware.pyを準備した。実ピンは検証中のみGPIOワーカーが所有した。

コンソールではwait→location→date→loading→video、指令-120/+120/-120まで確認。動画開始時の開動作で利用者が「ドアが開き始めるタイミングでRaspberryPiが再起動」と報告し、試験を中止した。再試行はしていない。正常な閉/終了・ファン停止は未確認で、検証成功とは扱わない。

再接続時23:45:56にuptime約1分、boot_id 7851a5d7-7acc-49a6-a07c-448c9006807c、PresenceGate自動起動PID1509を確認。検証プロセスは見つからなかった。vcgencmd get_throttledは再起動後0x0であり、前bootの電源低下がなかった証明にはならない。gpio12.jsonl/summary.jsonの出力は取得できず、最初のHighも読み戻しで確定できない。root logsには旧末尾と新startup間にNUL領域があることを観測したが、原因やファイルシステム障害の診断は未確定。

ファンONとモーター開始が近いことによる電源負荷・配線の影響は候補にとどまる。原因を断定せず、ファンの電源系統、ベース抵抗、保護ダイオードの有無を利用者へ照会した。再試験前に電源/配線と実扉位置を再確認する。T-033は未確認、原因調査はT-034。今回の実機試験・記録追加はコミット/pushしていない。

### 電源構成と設定変更（2026-12-14）

利用者によると、ドアモーター、12Vファン、Piへ給電する5V・3A DC-DCコンバータは同じ12Vラインに接続されている。12V電源の電流制限は試験時2Aで、利用者が4Aに変更した。ファンとドアモーターの起動負荷が重なって電流制限が作動し、DC-DCの入力やPiの5Vが落ちた可能性がある。保護の作動記録と電圧波形がないため原因は未確定。

23:48:49の読み取り確認では、再起動直後と同じboot IDでget_throttledは0x0。journalctlで利用できたのは現ブートのみ。電源・配線・保護部品の定格、ベース抵抗とファン駆動回路の保護、実扉の全閉を確認してから、4A条件でファン回転と停止を再試験する。可能なら起動時の12VとPi側5Vの変動も記録する。今回の確認では実GPIO操作なし。

### 4A設定での実機再試験（2026-12-14）

利用者が4A設定に対する電源・配線・保護部品の定格、ファン駆動回路の保護、扉の全閉を確認。通常アプリをSIGINTで終了し、既存の実機試験スクリプトで実GPIO・実天気取得を使う1サイクルを実施した。

GPIO12の読み戻しは起動時Low → 動画開始時High → 終了操作時Low → 解放前Low。Highは約11.34秒。扉は制御上の閉状態へ戻り、試験終了コード0、エラーなし。試験前後でPiのboot IDは一致し、試験後のget_throttledは0x0。通常アプリをPID2033で再起動した。証跡はtest/artifacts/20261214-235022-fan-4a/のsummary.json、gpio12.jsonl、restart.json。

以前の再起動は4A設定での今回の1サイクルでは再現しなかった。以前の電源保護作動は未計測のため原因として未確定。2026-12-14、利用者が動画再生中にファンが回り、再生終了時に停止したことを目視で確認した。実機のGPIO12読み戻しと利用者の目視結果を記録し、T-033を完了とした。

### ファン起動時の電流測定（2026-12-14）

利用者は試験時、ファンを起動したタイミングで電流計の表示が約1.8Aだったと報告した。電流計のサンプリング周波数は約3Hz（約0.33秒間隔）。サンプル間の短い電流ピークは捉えられない場合がある。変更前の2A制限を短時間超えて共有12Vライン、またはPi側の5Vが低下した可能性があり、前回の再起動の有力な仮説とする。約1.8Aは電流計の観測値で、真のピーク値、保護作動、電圧低下の実測値はいずれも未取得。

### 調査完了（T-034、2026-12-14）

ファンとドアモーターの起動が重なり、共有12V電源の2A電流制限により電圧が低下してPiが再起動したと推定する。ファン起動時は約1.8Aを観測したが、約3Hzの電流計では瞬時ピークを確認できず、電源保護作動と電圧低下も未計測。電流制限を4Aに変更した後の実機再試験1サイクルではPiの再起動は再発せず、動画再生中のファン回転と終了時の停止を利用者が目視で確認した。利用者の指示により、この推定原因と再試験結果をもってT-034を完了とする。
