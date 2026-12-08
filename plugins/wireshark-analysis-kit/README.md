# wireshark-analysis-kit

Wireshark のキャプチャ（.pcap / .pcapng）を AI に解析させるプラグインです。GitHub Copilot CLI と Claude Code で使えます。

通信トラブルの原因調査や、独自プロトコルの通信内容の確認に使えます。解析するのは既存のキャプチャだけで、キャプチャの取得とセキュリティの判断は行いません。

## 必要なもの

- GitHub Copilot CLI（1.0.107 以降）または Claude Code
- tshark 4.2 以降（Windows では Wireshark に同梱）
- [uv](https://docs.astral.sh/uv/)

Windows と Linux で動作します。macOS では確かめていません。

## インストール

```shell
copilot plugin marketplace add xclang-brain/plugin-market-place
copilot plugin install wireshark-analysis-kit@plugin-market-place
```

Claude Code では `copilot` を `claude` に置き換えてください。

## 使い方

キャプチャの場所と知りたいことを AI に伝えます。

```text
サーバーにつながりません。capture.pcap を調べて原因を教えてください。
```

AI が tshark でキャプチャを調べて報告します。報告には根拠のフレーム番号と表示フィルタが付くので、Wireshark で同じ箇所を確認できます。

## 独自のプロトコルを調べるとき

プロトコルの仕様書（Markdown）か Lua ディセクタを用意して、場所を依頼に書いてください。両方あると、より正確に調べられます。

```text
sensor.pcap を調べてください。仕様書は protocol.md、Lua ディセクタは sensor.lua です。
```

Lua ディセクタの作成は、このプラグインでは行いません。

## 知っておくこと

- キャプチャの中身は AI の事業者に送られます。第三者の認証情報や個人の情報が含まれていても、そのまま送られます。
- 出所の分からないキャプチャや Lua ディセクタには危険があります。Lua ディセクタはプログラムですが、プラグインは中身を確認しません。tshark は最新版を使ってください。
- コマンド実行時の確認を減らしたいときは、お使いの CLI の設定で行ってください。
- スクリプトの出力では、日本語は `\u3042` のような形式で表示されます。

## してはいけないこと

- 出所の分からないキャプチャや Lua ディセクタを使わないでください。
- 認証情報や個人の情報を含むキャプチャを、社内の規則を確認せずに使わないでください。
