# T-017 自動起動の実適用・確認記録

更新日: 2026-12-08

## 承認と適用範囲

利用者がRaspberry Pi起動時の自動実行を依頼し、T-017継続を指示した。D-071に実適用を記録し、開発側T-020と利用者確認T-017を分離する。

## 配置したファイル

| 配置先 | 内容 | 権限 |
| --- | --- | --- |
| /home/kokubo/.config/autostart/presencegate-autostart.desktop | デスクトップログイン後の起動 | 0644 |
| /home/kokubo/Desktop/PresenceGate.desktop | 同じ入口を使う手動起動 | 0755、metadata::trusted=true |

両方のExecは /bin/sh "/home/kokubo/share/PresenceGate_MainFirmware/scripts/run_presence_gate.sh"。起動スクリプトは/home/kokubo/.venvs/presencegate/bin/pythonとアプリ単位のxcbを使用する。起動登録に自動再起動は設定しない。配置前に同名ファイルがないことを確認し、上書きは行わなかった。

/etc/xdg/labwc/autostartは/usr/bin/lxsession-xdg-autostartを呼ぶ。LightDMの実効値はautologin-user=kokubo、autologin-session=rpd-labwc、user-session=rpd-labwcであり、自動ログインは既に設定済み。LightDMのシステム設定は変更していない。

## 開発側の確認

- scripts/prepare_desktop.pyで生成した内容を配置前後でdesktop-file-validateにより検証し、終了0。
- GIOから同じExec経路に--simulate --windowedを付けて起動。実GPIOには触れない。
- 初回の二重起動判定は2秒後の確認が早過ぎ、Qt初期化中の2プロセスを数えて中断した。後続確認では2つ目が「PresenceGate is already running. No GPIO accessed.」で退出し、1プロセスに収束した。
- 残る試験プロセスへSIGINTを送り、当該時刻のshutdown code=130を確認。終了後10秒間再起動なし、残プロセス0。
- 起動前のboot_idは1b37fde1-4f87-451a-9a41-cd9c509e424b。再起動後の別boot_id・新規セッション・実プロセス1つ・ログを照合する。
- 既存の/run/user/1000が0770というQt警告があり、単一起動ロックは/tmp/runtime-kokubo/presencegate.lockを使用した。権限を独断変更していない。再起動後の状態も確認する。

## 実機再起動・利用者確認

再起動前の作業保存・ドア閉状態は利用者が確認する。起動時に自動原点復帰は行わない。他のGPIOツールと同時使用しない。

SSHのsudo -n trueは「パスワードが必要です」で終了1。パスワードを収集せず、Piのデスクトップメニューから利用者に再起動してもらい、その後SSHで起動状況を確認する。その後、boot_idの変化と実GPIOアプリ1個を確認した。

確認項目は、自動ログイン後に待機画面が自動表示されること、1個だけ起動すること、Escで閉/解放して終了後に自動再起動しないこと、デスクトップアイコンから手動起動できること。設定配置・疑似GPIOでの起動確認だけで受け入れ完了にしない。

## 無効化・復旧

自動起動を無効化する場合は~/.config/autostart/presencegate-autostart.desktopにHidden=trueを追加するか、.desktop以外の拡張子へ退避する。元の生成内容はtest/artifacts/20261208-t017/deployment.jsonに保存してあり、差分確認して復元する。既存のOS自動ログイン設定とは分離する。今回、設定の削除・バックアップ復元は行っていない。

## 証跡

test/artifacts/20261208-t017/のdeployment.json、desktop-launch.log、desktop-validation.json、desktop-app-log-tail.txt。プロジェクトのコード・依存追加・コミット・プッシュは変更していない。

## 再起動後の確認（2026-12-08）

新boot_idは79db669a-5c8f-4c92-95ea-3878621eb3f6。PresenceGate.pyは実GPIOモードで1個（PID 1517）、起動時刻はboot後55.51秒。自動ログイン後のセッションで起動していることを確認した。場所/日付選択・実API取得・動画開始/開閉・待機復帰の利用者操作ログも確認した。初回の照会はboot後52.79秒で、実プロセスの起動55.51秒より前だったため未検出だった。自動起動失敗ではない。

証跡はafter-reboot.json。再起動・実プロセスと操作ログの開発側確認は完了。待機画面の自動表示、Esc終了後の再起動なし、手動アイコン/復旧の利用者確認はT-017に残す。アプリは現在起動中であり、追加の起動やモーター指令は送っていない。
