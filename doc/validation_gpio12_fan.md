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
