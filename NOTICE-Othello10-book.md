# Othello10.html の定石 book について

`docs/Othello10.html`（https://chosurenderrrr.github.io/OthelloPages/Othello10.html）には、
オセロ AI **Egaroucid** の book から作ったデータが入っています。

- 元のデータ: Egaroucid（作者 Takuto Yamana 氏）の `bin/resources/book.egbk3`
  https://github.com/Nyanyan/Egaroucid
- ライセンス: GNU General Public License v3.0（このリポジトリの `LICENSE-GPL-3.0.txt`）。
  ページの中の book のデータ（`<script id="book-data">` の中身）も、同じ GPL-3.0 で配布します。
- 中身: 元の book の全局面（1,303,235 局面）の評価値と、そこから数えた「うみがめ数」。
  ページを小さくするため、局面そのものではなく 48 ビットのハッシュで照合しています。
  評価値は元の book のまま、うみがめ数は Egaroucid の `umigame.hpp` と同じ数え方で計算し直した値です。
- 変換プログラム: `tools/o10_book.py`（このリポジトリにあります）。

## 作り直し方

```
python3 tools/o10_book.py /path/to/book.egbk3 --out o10_book.bin
```

できた `o10_book.bin` を zlib で圧縮し、base64 にしたものが、ページの `book-data` に入っています
（データの並びは `tools/o10_book.py` の先頭に書いてあります）。

## そのほか

- 定石名の表の石差も、同じ book の値です。
- Othello10.html のそれ以外の部分（探索エンジンや画面）は、Egaroucid のコードを含みません。
