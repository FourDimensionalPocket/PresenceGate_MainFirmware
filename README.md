# PresenceGate Raspberry Pi統合制御

更新日: 2026-12-09

## 開発状況

待機・場所選択・日付選択・読み込み・動画表示と、エラー・終了処理を実装した。GUIはPySide6、GPIO・天気・GIF・ログは分離プロセスで処理する。[要件定義](doc/requirements.md)、[設計資料](doc/architecture.md)、[タスク管理](doc/tasks.md)、[決定記録](doc/decisions.md)を参照。

Pi用venvとxcbで表示・疑似GPIO統合試験を実施した。実GPIO・実APIで正常サイクルが成功し、利用者も開閉・動画・最後の閉状態を確認済み。実エンコーダーでの場所/日付選択・確定・動画終了も利用者操作で成功した。長時間運転、表示確認の全項目、自動起動設定は実適用済みで、再起動後の開発側確認は完了し、利用者受け入れの残項目をT-017で管理する。完了済みの自動試験と区別する。

## 実行環境

Raspberry Pi 3B（Model B Rev 1.2）、Raspberry Pi OS Trixie 64ビット・デスクトップ付き、Python 3.13.5。Pi専用venvは /home/kokubo/.venvs/presencegate。APT版PySide6・lgpioをsystem-site-packages経由で使用し、アプリ単位でxcbを指定する。確認した版は[scripts/environment_versions.txt](scripts/environment_versions.txt)に記録した。

共有フォルダーの.venvはWindows用でありPiでは使用しない。依存変更後には再検証する。システム由来のpip check警告10件はT-010で影響評価済みだが、解消済みではない。

## 起動と操作

実GPIOで起動する前に利用者がドアを閉じ、GPIO配線・A4988のMS設定とMICROSTEPS=16を確認する。DoorTestや単体GPIOツールを同時実行しない。

~~~sh
cd /home/kokubo/share/PresenceGate_MainFirmware
sh scripts/run_presence_gate.sh
~~~

起動時はドアを動かさずENA HIGHで待機する。スイッチ押下でドアを開き場所選択、回転で場所・日付を選び押下で確定する。日付は選択開始日の今日～15日後。天気取得対象は選択地点の日本時間12時。動画中の押下で閉動作完了後に再生を終了し待機へ戻る。Escまたは端末Ctrl+Cは規定の閉動作・解放を経て終了する。制御異常では追加の開閉を行わず、再起動前に利用者が機械状態を確認して閉じ直す。

GPIOに触れずに起動だけを確認する場合：

~~~sh
sh scripts/run_presence_gate.sh --simulate --windowed
~~~

simulateはGPIOを疑似化する。通常の選択操作はエンコーダーのみのため、このモードでキーボード選択は行わない。通信も疑似化した自動サイクルは次の検証スクリプトを使用する。

## 設定とログ

settings.jsonはプロジェクト直下。locationsの配列順で場所を表示し、ID tokyoを初期選択とする。videosとweather_videosでGIF対応、appearanceでフォント・文字サイズ・配色・帯を変更する。変更は再起動で反映する。未知のキー・型不正・重複・不正参照・素材外パスは起動エラーとなる。

場所選択画面には日本地図を表示し、各場所を緯度・経度の位置に点で示して選択中を光らせる（D-075）。地図データはpresence_gate/japan_map.json（Natural Earth 1:50m、パブリックドメイン）で、scripts/build_japan_map.pyで再生成できる。

GIFはassets/weather/に配置する。表示は中央基準の拡大・切り抜きで画面全体を埋め、文字を重ねる。日本語フォントは指定値を優先し、利用可能な日本語フォントに代替する。今回の実機ではDroid Sans Fallbackを選定した。エンコーダー方向は実機確認後にpresence_gate/gpio_worker.pyのENCODER_REVERSEで調整できる。ソフトウェアデバウンスは追加していない。

ログはlogs/YYYY-MM-DD.logへ日本時間で保存する。当日から30日前より古い有効な日付名の通常ログだけを起動時・日跨ぎ時に削除し、リンクと他のファイルは削除しない。保存失敗は警告して通常操作を継続し、次の記録イベントで再試行する。

## テスト

~~~sh
QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 \
  /home/kokubo/.venvs/presencegate/bin/python -B -m unittest discover -s test -v
~~~

自動テストは設定、状態遷移・期限・異常競合、GPIOモック、天気要求、ログ、実素材の全フレーム・ループと破損処理、疑似GPIO/疑似天気の統合を検証する。実GPIOのピン確保・モーター動作は行わない。

デスクトップセッション内で表示と短時間性能を検証する場合：

~~~sh
/home/kokubo/.venvs/presencegate/bin/python -B scripts/validate_simulation.py \
  --seconds 15 --output test/artifacts/manual-validation
/home/kokubo/.venvs/presencegate/bin/python -B scripts/validate_entry.py
~~~

前者は実画面の画像・測定JSON・一時プロジェクトのログを保存する。GPIOと天気通信は疑似化される。後者も実GPIOを使わず単一起動・Ctrl+C終了・再起動を検証する。検証時も既に稼働中の統合アプリと同時起動しない。

既存の単体CLI・DoorTestは引き続き利用できる。実モーターが動くため、統合アプリ停止後に実行する。

## GIF応答監視（D-070）

次フレーム要求から5秒間応答がなければGIF再生エラーとする。初回準備10秒と各フレームの表示時間を維持し、閉動作・終了処理・制御異常を優先する。[実装と検証結果](doc/validation_d070.md)を参照。

~~~sh
QT_QPA_PLATFORM=offscreen /home/kokubo/.venvs/presencegate/bin/python -B test/d070_validation.py -v
~~~

GPIO/HTTPを疑似化し、実時間の8ケースを確認する。通常回帰は上記unittest discoverで実行する。

## T-014の追加検証

晴れ・雨各15分の再生と実時間の異常注入17項目を実施した。結果・計測条件・未確認事項は[検証記録](doc/validation_t014.md)を参照。通常のunittest discoverには実時間試験を含めない。

~~~sh
/home/kokubo/.venvs/presencegate/bin/python -B scripts/validate_long_pair.py
QT_QPA_PLATFORM=offscreen /home/kokubo/.venvs/presencegate/bin/python -B test/fault_validation.py -v
QT_QPA_PLATFORM=offscreen /home/kokubo/.venvs/presencegate/bin/python -B test/playback_stall_validation.py
~~~

これらはGPIO/通信を疑似化する。long_pairは晴れ・雨を各900秒実行し、異常試験は600秒・60秒など実際の期限を待つ。未完了の検証とは区別する。

## 導入・復旧

[運用・導入・復旧手順](doc/operations.md)を参照。ユーザー用の自動起動登録と手動起動アイコンを配置済み。既存のデスクトップ自動ログインを利用する。再起動後、実GPIOのアプリ1個が起動していることを確認済み。利用者の最終受け入れはT-017。[適用記録](doc/deployment_t017.md)を参照。終了後の自動再起動は設定しない。

## WindowsでGUIを調整するデモ

Python 3.11以上のWindows環境で、プロジェクトのフォルダーをPowerShellで開いて実行します。仮想環境はプロジェクト直下の`.venv`を使用します。

### 環境構築（初回のみ）

以下は今回検証したPython 3.13のインストール先を使用する例です。インストール先が異なる場合は、最初のコマンドのPythonパスを変更してください。

~~~powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r .\requirements-demo.txt
& .\.venv\Scripts\python.exe -m pip check
~~~

Windows用依存はPySide6とtzdata（IANAタイムゾーンデータ）です。lgpio等は導入しません。日本語フォントが必要です。天気ライブラリは通常ファイルとして収録済みで、submodule初期化は不要です。

### 起動（毎回）

~~~powershell
.\RunDemo.ps1 -Python .\.venv\Scripts\python.exe
~~~

標準はインターネット経由で選択場所・日付の天気を取得します。通信失敗は画面に表示します。疑似GPIOのため実際の扉は動きません。左/上で前、右/下で次、Enterで開始・決定・終了/復帰、Escでアプリ終了です。

晴れ・雨・くもり・雪のGUIを固定して調整する場合:

~~~powershell
.\RunDemo.ps1 -Python .\.venv\Scripts\python.exe -Weather sunny
.\RunDemo.ps1 -Python .\.venv\Scripts\python.exe -Weather rain
.\RunDemo.ps1 -Python .\.venv\Scripts\python.exe -Weather cloudy
.\RunDemo.ps1 -Python .\.venv\Scripts\python.exe -Weather snow
~~~

スクリプト実行が制限されている環境では、同じ仮想環境のPythonで直接起動できます。

~~~powershell
& .\.venv\Scripts\python.exe -B .\PresenceGate.py --demo
~~~

表示設定はsettings.jsonのappearanceです。Piと設定ファイルを共有・同期する場合は変更がPiにも反映されます。ログはlogs/demo/へ保存します。互換性の問題は原則WindowsのPython・依存・環境変数を整えて解決し、アプリに代替処理を追加しません。QT_QPA_PLATFORMを設定する場合はwindowsを指定し、Pi用のxcbを引き継がないでください。UTF-8を既定とする場合は、起動前にPowerShellで`$env:PYTHONUTF8='1'`を設定してください。

Windowsデモの実通信・操作・表示・終了の検証結果と未確認事項は[検証記録](doc/validation_windows_demo.md)を参照してください。

## 動画連動ファン（GPIO12）

BCM GPIO12（物理32番）でファン用トランジスタを制御します。動画の最初のフレームが表示されるとHigh、再生終了要求・無操作復帰・エラー・アプリ終了でLowになります。起動時とGPIO解放時もLowを出します。デモでは実ピンを操作しません。変更の適用はアプリの再起動後です。[検証結果と実機未確認事項](doc/validation_gpio12_fan.md)を参照してください。
