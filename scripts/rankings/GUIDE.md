# 상품 순위 글 만들기

글 하나가 폴더 하나다. `scripts/rankings/주소/`에 아래 네 파일을 두면 `/kr/ranking/주소/`에 글이 생긴다.

- `data.json`: 글에 쓸 값과 문장. `picks`에 적은 다섯 제품만 글에 나온다. 순위와 점수, 결론 문장은 값에서 저절로 계산된다.
- `links.json`: 제품마다 쿠팡 파트너스 링크(`https://link.coupang.com/`으로 시작). `picks`에 있는 다섯 개만 채우면 된다.
- `cover.jpg`: 공유 그림 1200x630. `art.svg`: 첫 화면과 목록에 쓰는 그림 640x360. 상품 사진과 상표는 쓰지 않는다.

## 공개하기

1. `links.json`을 채운다.
2. `python3 scripts/build_ranking.py check 주소`로 살핀다.
3. `python3 scripts/build_ranking.py publish 주소`로 만든다. 글, 목록, 메뉴, 첫 화면, 사이트맵, 피드가 함께 바뀐다. 링크가 비었거나 파트너스 링크가 아니면 아무것도 바꾸지 않고 멈춘다.
4. 바뀐 파일을 모두 커밋해 올린다.

## 상품 바꾸기

쿠팡에 없는 제품은 `picks`에서 빼고 예비 제품의 이름을 넣는다. 뺀 제품이 점수가 더 높으면 그 사실과 까닭(`left_out_reason`)이 글에 저절로 적힌다. `items`에서는 지우지 않는다. 값 점수는 시험한 제품 전체를 견줘 매기기 때문이다. 출처(`sources`)의 마지막 칸에 제품 이름을 적으면 그 제품이 글에 있을 때만 나온다.

## 미리 보기

`python3 scripts/build_ranking.py preview 주소 /tmp/폴더 --fake-links`는 사이트를 그 폴더에 베껴 시험용 링크로 만든다. 저장소는 바뀌지 않는다. `--fake-links`를 빼면 빈 링크 자리가 보인다.

## 지킬 것

- 제목 바로 아래의 광고 문구, 링크의 `rel="sponsored nofollow noopener"`는 만들기 도구가 넣는다. 지우지 않는다.
- 점수를 별점처럼 보이게 하거나 구조화 데이터에 넣지 않는다.
- 확인한 날(`checked`)은 값을 실제로 다시 본 날만 적는다.
