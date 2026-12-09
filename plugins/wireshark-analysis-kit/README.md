# wireshark-analysis-kit

Wireshark のキャプチャ（.pcap / .pcapng）を AI に解析させるプラグインです。GitHub Copilot CLI と Claude Code で使えます。

## インストール

tshark 4.2 以降と [uv](https://docs.astral.sh/uv/) が必要です。Windows と Linux で動作します（macOS では確かめていません）。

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

独自プロトコルを調べるときは、仕様書（Markdown）や Lua ディセクタの場所も伝えてください。Wireshark に入れてある Lua ディセクタはそのまま使われるので、場所を伝える必要はありません。

報告の形式は指定できます（例：「表にまとめて」）。指定しないときは、決まった見出しの報告になります。

## 知っておくこと

- **キャプチャの中身は AI の事業者に送られます。** 第三者の認証情報や個人の情報が含まれていても、そのまま送られます。
- 出所の分からないキャプチャや Lua ディセクタには危険があります。Lua ディセクタはプログラムですが、プラグインは中身を確認しません。tshark は最新版を使ってください。
