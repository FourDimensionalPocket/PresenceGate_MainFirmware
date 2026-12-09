# Windowsデモ検証記録

更新日: 2026-12-09

## 環境

- clone: C:/Users/cotec/Desktop/PresenceGate_MainFirmware
- origin: https://github.com/FourDimensionalPocket/PresenceGate_MainFirmware.git
- 親リビジョン: f4b1ec920289e404b06cd2dc15bbe04a0610869e
- Python 3.13.17、仮想環境 .venv（更新後のPythonで新規作成）。既存のPython 3.10環境は使用しない。
- requirements-demo.txtを導入。PySide6/Shiboken 6.8.2.1、tzdata 2026.6。pip check: No broken requirements found。
- Qtプラットフォーム windows。実GPIOを使わず、lgpio/pigpio/presence_gate.gpio_worker未読込をテストで確認。

## 実施結果

PowerShellから以下を実行。各ケースは別プロセス。

~~~powershell
$env:QT_QPA_PLATFORM='windows'
$env:DEMO_TEST_WEATHER='sunny'
& .\.venv\Scripts\python.exe -B -m unittest discover -s test -p test_demo.py -v
$env:DEMO_TEST_WEATHER='rain'
$env:DEMO_TEST_EXIT_VIDEO='1'
& .\.venv\Scripts\python.exe -B -m unittest discover -s test -p test_demo.py -v
~~~

- 固定晴れ: 成功（4.276秒）。右で次地点・左で元地点、下で翌日・上で当日、Enterで開始/決定、GIFの複数フレーム（cacheKey 10種類）を確認。Enterで閉/待機へ戻りEsc終了。
- 固定雨: 成功（4.182秒）。同じキー選択を確認し、GIF再生（11種類）の途中でEsc終了。疑似扉は閉状態、共有メモリ参照解放、ワーカー管理リスト空、子プロセス残存なし、shutdown code=0ログを確認。
- 固定晴れ/雨は強化前の既存テストでも各1件成功。
- 雨画面のスクリーンショットを開いて、背景・日本語表示・Enter案内を開発側確認。証跡 test/artifacts/demo-rain-video.png、demo-sunny-video.png（Git管理対象外）。

## 実天気取得の阻害事項と解消

実通信モードの初回試験は失敗。No module named 'tobira_weather'でエラー画面へ進み、テストは35秒でタイムアウトした。HTTP応答を取得できたとは扱わない。

親Gitはtobira-weatherをgitlink（160000、a3479fe143dd232ca7e9f5b125a227156bfaf069）として登録しているが、.gitmodulesが存在せず、clone先のフォルダーは空。git submodule statusもno submodule mappingで失敗。Pythonの互換性問題ではない。取得元を推測したり疑似通信へ切り替えたりせず、元リポジトリURL確認後に依存を展開し、実通信検証を再実行する。

その後、利用者がPi側の通常登録とcommit/pushを承認。2026-12-09、git rm --cachedとgit addで通常ファイル25件へ置き換え、75832b8をmainへpush。Windowsはgit pull --ff-onlyで反映済み。gitlinkと.gitmodulesへの依存を解消した。既存のDoorMotorCtrlのpyc変更はコミット対象外。

## 起動方法・未確認事項

~~~powershell
.\RunDemo.ps1 -Python .\.venv\Scripts\python.exe -Weather rain
~~~

実天気取得・通常エントリーポイント・通信中終了は下記の追加検証で確認済み。利用者の見た目・操作受け入れはT-022として別管理。Piの実GPIOアプリは再起動せず、運用設定は変更していない。

## 依存登録修正後の追加検証

- 実通信デモ: 6.873秒で成功。固定天気変数を指定せずOpen-Meteoから東京・2026-12-09正午の「雨」を取得。複数GIFフレーム11種類、方向キーの選択結果、Enter開始/決定/閉・復帰、Esc終了、共有メモリ解放・子プロセス残存なしを確認。実画面demo-live-video.pngを開き、日本語・背景・案内表示を開発側確認。
- 実HTTP要求待ちでEsc: DEMO_TEST_EXIT_WEATHER=1、1.513秒で成功。pending weatherがある状態で終了し、疑似扉閉、ワーカー/共有メモリ解放、子プロセス残存なし、shutdown code=0を確認。天気応答の成功を待つ試験とは区別する。
- RunDemo.ps1の実起動: test/validate_demo_launcher.pyで成功（LAUNCHER_OK）。Windowsのネイティブキー入力を送り、実際のPresenceGate.pyと単一起動ロックを通して起動。ログ上の選択は名古屋・2026-12-10、実HTTPでRAIN 雨、videoへ移行、Escで疑似閉動作後shutdown code=0。ウィンドウ消失とランチャー終了コード0を確認。厳密なキー方向の判定はQtTest側で行う。
- Windows関連回帰: frame_watchdog 23件、encoder 5件成功。workersは初回9件中7件成功、文字コードとシンボリックリンク権限で2件エラー。PYTHONUTF8=1で文字コードを環境側で解決し、シンボリックリンクを必要とするtest_jst_retention_and_non_targetsを除く8件すべて成功。アプリ互換コードは追加していない。
- シンボリックリンク試験1件はWinError 1314のため未実施。Windowsの開発者モードやシステム権限は変更していない。以前のPi回帰は64件成功だが、Windowsで全件成功したとは扱わない。

~~~powershell
$env:QT_QPA_PLATFORM='windows'
$env:PYTHONUTF8='1'
$env:PYTHONIOENCODING='utf-8'
# 固定天気/終了条件の変数を設定していない新しいPowerShellで実行
& .\.venv\Scripts\python.exe -B -m unittest discover -s test -p test_demo.py -v
$env:DEMO_TEST_EXIT_WEATHER='1'
& .\.venv\Scripts\python.exe -B -m unittest discover -s test -p test_demo.py -v
Remove-Item Env:DEMO_TEST_EXIT_WEATHER
& .\.venv\Scripts\python.exe -B test\validate_demo_launcher.py
~~~

## 残る確認

T-022の利用者受け入れ、Windowsでの長時間連続運転、シンボリックリンクを必要とする既存試験は未確認。今回の短時間試験を長期安定性やPi実GPIO試験の代わりにしない。
