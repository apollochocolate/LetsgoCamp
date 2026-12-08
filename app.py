import hashlib
import json
from datetime import datetime
import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components
import firebase_admin
from firebase_admin import credentials, firestore

# ==================== 기본 설정 ====================
FIREBASE_KEY_PATH = "firebase_key.json"
GOCAMPING_BASE_URL = "https://apis.data.go.kr/B551011/GoCamping/basedList"

st.set_page_config(page_title="캠핑어디 갈까?", page_icon="⛺", layout="wide")

if "user_id" not in st.session_state:
    st.session_state["user_id"] = None


# ==================== 1. Secrets 안전 로드 ====================
def get_secret(key: str, default: str = "") -> str:
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


# ==================== 2. Firebase 초기화 및 인증 ====================
@st.cache_resource
def init_firestore():
    if not firebase_admin._apps:
        # Streamlit Cloud 배포 시 secrets.toml의 [firebase] 섹션 지원, 로컬은 json 파일 사용
        try:
            if "firebase" in st.secrets:
                cred = credentials.Certificate(dict(st.secrets["firebase"]))
            else:
                cred = credentials.Certificate(FIREBASE_KEY_PATH)
        except Exception:
            cred = credentials.Certificate(FIREBASE_KEY_PATH)
        firebase_admin.initialize_app(cred)
    return firestore.client()


try:
    db = init_firestore()
    USERS_COL = db.collection("users")
    firebase_ready = True
except Exception as e:
    firebase_ready = False
    st.sidebar.warning(f"Firebase 연결 확인 필요: {e}")


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def signup_user(user_id: str, password: str) -> tuple[bool, str]:
    if not firebase_ready:
        return False, "Firebase가 연결되지 않았습니다."
    user_id = user_id.strip()
    if not user_id or not password:
        return False, "아이디와 비밀번호를 모두 입력하세요."
    doc_ref = USERS_COL.document(user_id)
    if doc_ref.get().exists:
        return False, "이미 사용 중인 아이디입니다."

    doc_ref.set({
        "password": hash_password(password),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    return True, "회원가입 완료! 로그인 탭에서 로그인하세요."


def login_user(user_id: str, password: str) -> tuple[bool, str]:
    if not firebase_ready:
        return False, "Firebase가 연결되지 않았습니다."
    user_id = user_id.strip()
    if not user_id or not password:
        return False, "아이디와 비밀번호를 입력하세요."
    doc = USERS_COL.document(user_id).get()
    if not doc.exists:
        return False, "존재하지 않는 아이디입니다."
    if doc.to_dict().get("password") != hash_password(password):
        return False, "비밀번호가 일치하지 않습니다."
    return True, f"{user_id}님 환영합니다!"


# ==================== 3. 사용자별 북마크 CRUD ====================
def add_bookmark(user_id: str, camp: dict, memo: str):
    if not firebase_ready:
        st.error("Firebase 연결 상태를 확인하세요.")
        return
    doc_id = str(camp["contentId"])
    USERS_COL.document(user_id).collection("bookmarks").document(doc_id).set({
        "contentId": doc_id,
        "facltNm": camp.get("facltNm", ""),
        "induty": camp.get("induty", ""),
        "doNm": camp.get("doNm", ""),
        "sigunguNm": camp.get("sigunguNm", ""),
        "addr1": camp.get("addr1", ""),
        "tel": camp.get("tel", ""),
        "lineIntro": camp.get("lineIntro", ""),
        "sbrsCl": camp.get("sbrsCl", ""),
        "firstImageUrl": camp.get("firstImageUrl", ""),
        "mapX": camp.get("mapX", ""),
        "mapY": camp.get("mapY", ""),
        "memo": memo,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })


def get_bookmarks(user_id: str) -> list[dict]:
    if not firebase_ready:
        return []
    docs = (
        USERS_COL.document(user_id)
        .collection("bookmarks")
        .order_by("saved_at", direction=firestore.Query.DESCENDING)
        .stream()
    )
    return [{"doc_id": d.id, **d.to_dict()} for d in docs]


def delete_bookmark(user_id: str, doc_id: str):
    if firebase_ready:
        USERS_COL.document(user_id).collection("bookmarks").document(doc_id).delete()


# ==================== 4. 고캠핑 공공데이터 API 호출 ====================
@st.cache_data(ttl=3600, show_spinner="전국 캠핑장 데이터를 불러오는 중입니다...")
def fetch_camping_data() -> pd.DataFrame:
    api_key = get_secret("GOCAMPING_API_KEY")

    if api_key and "여기에" not in api_key:
        params = {
            "serviceKey": api_key,
            "numOfRows": 1000,
            "pageNo": 1,
            "MobileOS": "ETC",
            "MobileApp": "WhereToCampApp",
            "_type": "json",
        }
        try:
            res = requests.get(GOCAMPING_BASE_URL, params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                items = (
                    data.get("response", {})
                    .get("body", {})
                    .get("items", {})
                    .get("item", [])
                )
                if items:
                    df = pd.DataFrame(items)
                    required_cols = [
                        "contentId", "facltNm", "induty", "doNm", "sigunguNm",
                        "addr1", "tel", "lineIntro", "sbrsCl", "firstImageUrl", "mapX", "mapY"
                    ]
                    for col in required_cols:
                        if col not in df.columns:
                            df[col] = ""
                    return df[required_cols].fillna("").astype(str)
            else:
                st.sidebar.error(f"고캠핑 API 응답 오류 ({res.status_code})")
        except Exception as e:
            st.sidebar.error(f"고캠핑 API 호출 실패: {e}")

    # API 키 설정 전 테스트용 샘플 데이터
    sample_data = [
        {
            "contentId": "1001", "facltNm": "자라섬캠핑장", "induty": "자동차야영장",
            "doNm": "경기도", "sigunguNm": "가평군", "addr1": "경기도 가평군 가평읍 자라섬로 60",
            "tel": "031-8078-8029", "lineIntro": "북한강변에서 즐기는 쾌적한 오토캠핑",
            "sbrsCl": "전기,무선인터넷,장작판매,온수,놀이터", "firstImageUrl": "",
            "mapX": "127.5236", "mapY": "37.8211"
        },
        {
            "contentId": "1002", "facltNm": "망상오토캠핑리조트", "induty": "자동차야영장,카라반",
            "doNm": "강원도", "sigunguNm": "동해시", "addr1": "강원특별자치도 동해시 동해대로 6370",
            "tel": "033-539-3600", "lineIntro": "동해 바다가 바로 앞인 명품 해변 캠핑장",
            "sbrsCl": "전기,온수,마트.편의점,산책로", "firstImageUrl": "",
            "mapX": "129.0913", "mapY": "37.5906"
        },
        {
            "contentId": "1003", "facltNm": "대저캠핑장", "induty": "일반야영장,자동차야영장",
            "doNm": "부산시", "sigunguNm": "강서구", "addr1": "부산광역시 강서구 대저1동 1-5",
            "tel": "051-971-6011", "lineIntro": "낙동강 생태공원 속 도심형 힐링 캠핑장",
            "sbrsCl": "전기,무선인터넷,온수,운동장", "firstImageUrl": "",
            "mapX": "128.9839", "mapY": "35.2111"
        },
        {
            "contentId": "1004", "facltNm": "중문진실캠핑장", "induty": "글램핑,일반야영장",
            "doNm": "제주도", "sigunguNm": "서귀포시", "addr1": "제주특별자치도 서귀포시 중문관광로 72",
            "tel": "064-738-1234", "lineIntro": "한라산과 제주 바다를 동시에 품은 글램핑",
            "sbrsCl": "전기,무선인터넷,온수,물놀이장", "firstImageUrl": "",
            "mapX": "126.4122", "mapY": "33.2497"
        },
    ]
    return pd.DataFrame(sample_data)


# ==================== 5. 카카오지도 HTML 렌더링 ====================
def render_kakao_map(camp_list: list[dict], height: int = 500):
    js_key = get_secret("KAKAO_JS_KEY")
    if not js_key or "여기에" in js_key:
        st.info("💡 `.streamlit/secrets.toml`에 `KAKAO_JS_KEY`를 입력하면 카카오 지도가 표시됩니다.")
        return

    valid_camps = []
    for c in camp_list[:40]:
        try:
            lat = float(c.get("mapY", 0))
            lng = float(c.get("mapX", 0))
            if 32.0 <= lat <= 39.0 and 124.0 <= lng <= 132.0:
                valid_camps.append({**c, "lat": lat, "lng": lng})
        except (ValueError, TypeError):
            continue

    camps_json = json.dumps(valid_camps, ensure_ascii=False)

    html_code = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <style>
            html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; }}
            #map {{ width: 100%; height: {height}px; border-radius: 10px; background-color: #f3f4f6; }}
            .info-win {{ padding: 8px 10px; font-size: 13px; line-height: 1.5; max-width: 250px; }}
            .info-title {{ font-weight: bold; color: #15803d; margin-bottom: 4px; }}
        </style>
    </head>
    <body>
        <div id="map"></div>
        <script>
            function initKakaoMap() {{
                kakao.maps.load(function() {{
                    const camps = {camps_json};
                    const container = document.getElementById('map');
                    const map = new kakao.maps.Map(container, {{
                        center: new kakao.maps.LatLng(36.5, 127.8),
                        level: 12
                    }});
                    const bounds = new kakao.maps.LatLngBounds();
                    let activeInfoWindow = null;

                    camps.forEach(function(camp) {{
                        const coords = new kakao.maps.LatLng(camp.lat, camp.lng);
                        const marker = new kakao.maps.Marker({{ map: map, position: coords }});

                        const content = `
                            <div class="info-win">
                                <div class="info-title">⛺ ${{camp.facltNm}}</div>
                                <div>유형: ${{camp.induty || '-'}}</div>
                                <div>주소: ${{camp.addr1 || '-'}}</div>
                                <div>전화: ${{camp.tel || '-'}}</div>
                            </div>
                        `;
                        const infowindow = new kakao.maps.InfoWindow({{ content: content, removable: true }});

                        kakao.maps.event.addListener(marker, 'click', function() {{
                            if (activeInfoWindow) activeInfoWindow.close();
                            infowindow.open(map, marker);
                            activeInfoWindow = infowindow;
                        }});

                        bounds.extend(coords);
                    }});

                    if (camps.length === 1) {{
                        map.setCenter(new kakao.maps.LatLng(camps[0].lat, camps[0].lng));
                        map.setLevel(5);
                    }} else if (camps.length > 1) {{
                        map.setBounds(bounds);
                    }}
                }});
            }}

            const script = document.createElement('script');
            script.src = "https://dapi.kakao.com/v2/maps/sdk.js?appkey={js_key}&autoload=false";
            script.onload = initKakaoMap;
            script.onerror = function() {{
                document.getElementById('map').innerHTML =
                    "<div style='padding:20px; color:#dc2626;'>❌ 카카오맵 로드 실패: JavaScript 키, 도메인(localhost:8501) 등록, 또는 카카오맵 ON 설정을 확인해주세요.</div>";
            }};
            document.head.appendChild(script);
        </script>
    </body>
    </html>
    """
    components.html(html_code, height=height + 10)


# ==================== 6. 메인 UI 구성 ====================
st.title("⛺ 캠핑어디 갈까? 지도 및 북마크")
st.caption("한국관광공사 고캠핑 정보 + 카카오맵 + Firebase 개인별 캠핑장 북마크")

df_all = fetch_camping_data()
current_user = st.session_state["user_id"]

with st.sidebar:
    # --- 회원 가입 / 로그인 ---
    st.header("👤 계정")
    if current_user:
        st.success(f"**{current_user}**님 로그인 중")
        if st.button("로그아웃", use_container_width=True):
            st.session_state["user_id"] = None
            st.rerun()
    else:
        auth_tab1, auth_tab2 = st.tabs(["로그인", "회원가입"])
        with auth_tab1:
            login_id = st.text_input("아이디", key="login_id")
            login_pw = st.text_input("비밀번호", type="password", key="login_pw")
            if st.button("로그인", use_container_width=True, type="primary"):
                ok, msg = login_user(login_id, login_pw)
                if ok:
                    st.session_state["user_id"] = login_id.strip()
                    st.rerun()
                else:
                    st.error(msg)

        with auth_tab2:
            signup_id = st.text_input("새 아이디", key="signup_id")
            signup_pw = st.text_input("새 비밀번호", type="password", key="signup_pw")
            if st.button("가입하기", use_container_width=True):
                ok, msg = signup_user(signup_id, signup_pw)
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)

    st.divider()

    # --- 검색 필터 ---
    st.header("🔍 캠핑장 검색 필터")
    do_list = sorted([d for d in df_all["doNm"].unique() if d])
    selected_do = st.selectbox("도/시 선택", ["전체"] + do_list)

    if selected_do != "전체":
        sigungu_list = sorted([s for s in df_all[df_all["doNm"] == selected_do]["sigunguNm"].unique() if s])
    else:
        sigungu_list = []
    selected_sigungu = st.selectbox("시/군/구 선택", ["전체"] + sigungu_list)

    induty_options = ["전체", "일반야영장", "자동차야영장", "글램핑", "카라반"]
    selected_induty = st.selectbox("캠핑 유형", induty_options)
    keyword = st.text_input("검색어 (캠핑장명, 부대시설, 주소)", placeholder="예: 글램핑, 수영장, 계곡")

tab_explore, tab_bookmarks = st.tabs(["🗺️ 캠핑장 탐색 및 지도", "⭐ 내 캠핑 북마크"])

# --- 탭 1: 캠핑장 탐색 및 지도 ---
with tab_explore:
    filtered_df = df_all.copy()
    if selected_do != "전체":
        filtered_df = filtered_df[filtered_df["doNm"] == selected_do]
    if selected_sigungu != "전체":
        filtered_df = filtered_df[filtered_df["sigunguNm"] == selected_sigungu]
    if selected_induty != "전체":
        filtered_df = filtered_df[filtered_df["induty"].str.contains(selected_induty, na=False)]
    if keyword.strip():
        kw = keyword.strip()
        cond = (
            filtered_df["facltNm"].str.contains(kw, case=False, na=False)
            | filtered_df["addr1"].str.contains(kw, case=False, na=False)
            | filtered_df["sbrsCl"].str.contains(kw, case=False, na=False)
            | filtered_df["lineIntro"].str.contains(kw, case=False, na=False)
        )
        filtered_df = filtered_df[cond]

    filtered_df = filtered_df.reset_index(drop=True)
    st.caption(f"검색 결과: **{len(filtered_df)}곳** (지도에는 상위 최대 40개 캠핑장이 표시됩니다)")

    if filtered_df.empty:
        st.info("조건에 맞는 캠핑장이 없습니다. 필터를 변경해 보세요.")
    else:
        col_map, col_detail = st.columns([3, 2])

        with col_map:
            render_kakao_map(filtered_df.to_dict(orient="records"), height=520)

        with col_detail:
            st.subheader("캠핑장 상세 및 북마크 저장")
            camp_labels = [
                f"[{row['induty'] or '야영장'}] {row['facltNm']} ({row['sigunguNm']})"
                for _, row in filtered_df.iterrows()
            ]
            selected_idx = st.selectbox(
                "상세 보기할 캠핑장을 선택하세요",
                range(len(filtered_df)),
                format_func=lambda i: camp_labels[i],
            )
            camp = filtered_df.iloc[selected_idx].to_dict()

            with st.container(border=True):
                if camp.get("firstImageUrl"):
                    st.image(camp["firstImageUrl"], use_container_width=True)
                st.markdown(f"### ⛺ {camp['facltNm']}")
                if camp.get("lineIntro"):
                    st.caption(camp["lineIntro"])
                st.write(f"**유형:** {camp['induty'] or '-'}")
                st.write(f"**주소:** {camp['addr1'] or '-'}")
                st.write(f"**연락처:** {camp['tel'] or '-'}")
                st.write(f"**부대시설:** {camp['sbrsCl'] or '정보 없음'}")

                if current_user:
                    memo = st.text_input(
                        "한줄 메모 (선택)",
                        placeholder="예: 가을 단풍 명소, 전기 릴선 30m 필수",
                        key=f"memo_{camp['contentId']}",
                    )
                    if st.button("⭐ 내 북마크에 저장", use_container_width=True, type="primary"):
                        add_bookmark(current_user, camp, memo)
                        st.success(f"'{camp['facltNm']}'을(를) 내 북마크에 저장했습니다.")
                else:
                    st.info("좌측 사이드바에서 **로그인**하면 나만의 북마크를 저장할 수 있습니다.")

        st.divider()
        st.subheader("📋 검색된 캠핑장 목록")
        st.dataframe(
            filtered_df[["doNm", "sigunguNm", "induty", "facltNm", "addr1", "tel", "sbrsCl"]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "doNm": "도/시",
                "sigunguNm": "시/군/구",
                "induty": "캠핑유형",
                "facltNm": "캠핑장명",
                "addr1": "주소",
                "tel": "연락처",
                "sbrsCl": "부대시설",
            },
        )

# --- 탭 2: 내 캠핑 북마크 ---
with tab_bookmarks:
    if not current_user:
        st.warning("좌측 사이드바에서 로그인하면 저장한 캠핑장 목록을 확인할 수 있습니다.")
    else:
        bookmarks = get_bookmarks(current_user)
        st.caption(f"**{current_user}**님의 저장된 캠핑장: **{len(bookmarks)}곳**")

        if not bookmarks:
            st.info("아직 저장된 북마크가 없습니다. 탐색 탭에서 마음에 드는 캠핑장을 추가해 보세요.")
        else:
            render_kakao_map(bookmarks, height=400)
            st.divider()
            for bm in bookmarks:
                with st.container(border=True):
                    c1, c2 = st.columns([5, 1])
                    with c1:
                        st.markdown(f"**⛺ {bm['facltNm']}** · `{bm.get('induty') or '야영장'}`")
                        st.write(f"📍 {bm.get('addr1') or '-'}  |  📞 {bm.get('tel') or '-'}")
                        if bm.get("sbrsCl"):
                            st.caption(f"🏕️ 부대시설: {bm['sbrsCl']}")
                        if bm.get("memo"):
                            st.info(f"📝 메모: {bm['memo']}")
                        st.caption(f"저장일시: {bm.get('saved_at', '-')}")
                    with c2:
                        if st.button("삭제", key=f"del_{bm['doc_id']}", use_container_width=True):
                            delete_bookmark(current_user, bm["doc_id"])
                            st.rerun()