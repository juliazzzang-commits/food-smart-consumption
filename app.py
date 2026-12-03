
import gradio as gr
import pandas as pd
import uuid
import re
import os
from datetime import datetime, timedelta

# --- Step 0: Robustly Load DataFrames from system storage ---
def load_data_file(filename, fallback_cols):
    paths = [filename, os.path.join('/content', filename), os.path.join('.', filename)]
    for path in paths:
        if os.path.exists(path):
            print(f"[성공] 데이터를 다음 경로에서 찾았습니다: {path}")
            if path.endswith('.gz'):
                return pd.read_csv(path, low_memory=False)
            else:
                return pd.read_csv(path)
    print(f"[경고] {filename} 파일을 찾지 못해 빈 데이터프레임을 생성합니다.")
    return pd.DataFrame(columns=fallback_cols)

# Force re-load to ensure DataFrames are populated with actual data
df_food_info = load_data_file('food_info.csv', ['식품명', '식품군', '식품 상태', '보관방법', '권장 보관 기간', '기간 산정 기준', '보관 조건'])
df_food_info.columns = df_food_info.columns.str.strip()

df_barcode = load_data_file('C005.csv.gz', ['BAR_CD', 'PRDLST_NM', 'BSSH_NM', 'POG_DAYCNT'])
df_barcode['BAR_CD'] = df_barcode['BAR_CD'].astype(str).str.strip()

print(f"로드 완료 - 신선식품 데이터: {len(df_food_info)}건, 가공식품 바코드 데이터: {len(df_barcode)}건")

# --- State Initialization ---
food_inventory = []

# --- Merged Helper Functions & Core Logic ---
def parse_storage_period(period_str):
    default_days = 3
    s = str(period_str).replace(' ', '')

    month_match = re.findall(r'(\d+)(?:~(\d+))?개월', s)
    if month_match:
        nums = [int(n) for n in month_match[0] if n]
        max_val = max(nums)
        return max_val * 30

    week_match = re.findall(r'(\d+)(?:~(\d+))?주', s)
    if week_match:
        nums = [int(n) for n in week_match[0] if n]
        max_val = max(nums)
        return max_val * 7

    day_match = re.findall(r'(\d+)(?:~(\d+))?일', s)
    if day_match:
        nums = [int(n) for n in day_match[0] if n]
        max_val = max(nums)
        return max_val

    if '당일~1일' in s or '당일' in s or '1일' in s:
        return 1
    if '익을 때까지' in s:
        return 5

    return default_days

def calculate_expiry_date(start_date_str, storage_period_str):
    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
    except ValueError:
        start_date = datetime.now()

    days_to_add = parse_storage_period(storage_period_str)
    expiry_date = start_date + timedelta(days=days_to_add)
    return expiry_date.strftime('%Y-%m-%d'), days_to_add

def get_fresh_food_info(food_name):
    if df_food_info.empty:
        return pd.DataFrame()
    results = df_food_info[df_food_info['식품명'].str.contains(food_name, case=False, na=False)]
    return results

def lookup_processed_food(barcode_input):
    if df_barcode.empty:
        return {
            'found': False,
            'PRDLST_NM': None,
            'BSSH_NM': None,
            'POG_DAYCNT': None,
            'message': '가공식품 바코드 데이터가 로드되지 않았습니다.'
        }

    query_barcode = str(barcode_input).strip()
    matches = df_barcode[df_barcode['BAR_CD'] == query_barcode]

    if matches.empty:
        return {
            'found': False,
            'PRDLST_NM': None,
            'BSSH_NM': None,
            'POG_DAYCNT': None,
            'message': '바코드를 찾을 수 없습니다. 정보를 직접 입력해주세요.'
        }

    if len(matches) > 1:
        matches = matches.copy()
        matches['non_null_count'] = matches.notnull().sum(axis=1)
        matches = matches.sort_values(by='non_null_count', ascending=False)

    best_match = matches.iloc[0]

    def clean_val(val):
        if pd.isna(val):
            return None
        return str(val).strip()

    return {
        'found': True,
        'PRDLST_NM': clean_val(best_match.get('PRDLST_NM', '식품명 정보 없음')),
        'BSSH_NM': clean_val(best_match.get('BSSH_NM', '제조사 정보 없음')),
        'POG_DAYCNT': clean_val(best_match.get('POG_DAYCNT', '유통기한 정보 없음')),
        'message': '바코드가 성공적으로 조회되었습니다.'
    }

def add_food_item(name, food_type, storage_start_date, storage_period, deadline):
    item = {
        'id': str(uuid.uuid4())[:8],
        'name': name.strip(),
        'type': food_type,
        'start_date': storage_start_date,
        'storage_period': storage_period,

        'deadline': deadline
    }
    food_inventory.append(item)
    return item

def get_sorted_inventory():
    def get_sort_key(item):
        try:
            return datetime.strptime(item['deadline'], '%Y-%m-%d')
        except (ValueError, TypeError):
            return datetime.max
    return sorted(food_inventory, key=get_sort_key)

def delete_food_item(item_id):
    global food_inventory
    initial_length = len(food_inventory)
    food_inventory = [item for item in food_inventory if item['id'] != item_id]
    return len(food_inventory) < initial_length

def update_inventory_view():
    sorted_list = get_sorted_inventory()
    if not sorted_list:
        return pd.DataFrame(columns=['ID', '식품명', '분류', '보관시작일', '보관기간', '소비/보관기한'])

    data = []
    for item in sorted_list:
        data.append({
            'ID': item['id'],
            '식품명': item['name'],
            '분류': item['type'],
            '보관시작일': item['start_date'],
            '보관기간': item['storage_period'],
            '소비/보관기한': item['deadline']
        })
    return pd.DataFrame(data)

# --- Event Handlers ---
def on_search_fresh_food(food_name):
    if not food_name.strip():
        return gr.update(choices=[], value=None, label="검색 결과")
    results = get_fresh_food_info(food_name)
    if results.empty:
        return gr.update(choices=[], value=None, label="검색 결과 없음")

    choices = [f"{row['식품명']} (보관방법: {row['보관방법']} | {row['권장 보관 기간']})" for _, row in results.iterrows()]
    return gr.update(choices=choices, value=choices[0], label=f"검색 결과 ({len(choices)}건)")

def on_select_fresh_food(selected_str, start_date):
    if not selected_str:
        return "", "", ""

    food_name = selected_str.split(" (")[0].strip()
    res = get_fresh_food_info(food_name)
    if res.empty:
        return food_name, "정보 없음", start_date

    row = res.iloc[0]
    storage_period = row['권장 보관 기간']
    expiry_date, _ = calculate_expiry_date(start_date, storage_period)
    return food_name, storage_period, expiry_date

def on_add_fresh_food(name, start_date, storage_period, deadline):
    if not name:
        return update_inventory_view(), "", "식품명을 입력해주세요."
    add_food_item(name, "신선식품", start_date, storage_period, deadline)
    # Returns: (Updated inventory table, cleared food name text box, status message)
    return update_inventory_view(), "", f"신선식품 '{name}'이(가) 성공적으로 냉장고에 등록되었습니다."

def on_lookup_barcode(barcode_input):
    result = lookup_processed_food(barcode_input)
    if result['found']:
        today_str = datetime.now().strftime('%Y-%m-%d')
        calculated_deadline, _ = calculate_expiry_date(today_str, result['POG_DAYCNT'])
        return (
            gr.update(value=result['PRDLST_NM']),
            gr.update(value=result['POG_DAYCNT']),
            gr.update(value=calculated_deadline),
            f"조회 성공: {result['message']}"
        )
    else:
        return (
            gr.update(value=""),
            gr.update(value=""),
            gr.update(value=datetime.now().strftime('%Y-%m-%d')),
            f"조회 실패: {result['message']}"
        )

def on_add_processed_food(name, start_date, storage_period, deadline):
    if not name:
        return update_inventory_view(), "", "제품명을 입력해주세요."
    add_food_item(name, "가공식품", start_date, storage_period, deadline)
    # Returns: (Updated inventory table, cleared product name text box, status message)
    return update_inventory_view(), "", f"가공식품 '{name}'이(가) 성공적으로 냉장고에 등록되었습니다."

def on_delete_item(item_id):
    if not item_id:
        return update_inventory_view(), "삭제할 아이템 ID를 입력해주세요."
    success = delete_food_item(item_id.strip())
    if success:
        return update_inventory_view(), f"ID '{item_id}' 아이템이 정상적으로 삭제되었습니다."
    else:
        return update_inventory_view(), f"ID '{item_id}' 아이템을 찾을 수 없습니다."

# --- Gradio UI Layout ---
with gr.Blocks(title="스마트 냉장고 식재료 관리 시스템") as demo:
    gr.Markdown("# 🍎 스마트 냉장고 식재료 관리 시스템 (Smart Fridge Management)")
    gr.Markdown("신선식품의 보관 수명을 자동 예측하고 가공식품의 바코드를 조회하여 통합 냉장고 인벤토리를 편리하게 관리하세요.")

    with gr.Tabs():
        # Tab 1: Fresh Food
        with gr.TabItem("🥬 신선식품 등록"):
            gr.Markdown("### 신선식품 검색 및 보관 기한 자동 계산")
            with gr.Row():
                with gr.Column():
                    fresh_search_input = gr.Textbox(label="식재료 검색 (예: 당근, 양파, 소고기)", placeholder="식재료 이름을 입력하면 자동 검색됩니다...")
                    search_btn = gr.Button("검색")
                    fresh_search_results = gr.Radio(choices=[], label="검색 결과", interactive=True)

                with gr.Column():
                    fresh_name = gr.Textbox(label="등록 식재료명", interactive=True)
                    fresh_start_date = gr.Textbox(label="보관 시작일", value=datetime.now().strftime('%Y-%m-%d'))
                    fresh_period = gr.Textbox(label="권장 보관 기간", interactive=True)
                    fresh_deadline = gr.Textbox(label="계산된 보관 기한", interactive=True)
                    add_fresh_btn = gr.Button("냉장고에 등록", variant="primary")
                    fresh_status = gr.Textbox(label="상태 메시지", interactive=False)

        # Tab 2: Processed Food
        with gr.TabItem("🥫 가공식품 등록"):
            gr.Markdown("### 바코드 조회 및 수동 가공식품 등록")
            with gr.Row():
                with gr.Column():
                    barcode_input = gr.Textbox(label="바코드 번호 입력", placeholder="예: 8801649120355")
                    barcode_btn = gr.Button("바코드 정보 조회")
                    barcode_status = gr.Textbox(label="조회 메시지", interactive=False)

                with gr.Column():
                    proc_name = gr.Textbox(label="제품명 (자동입력/수동수정)", interactive=True)
                    proc_start_date = gr.Textbox(label="등록일(오늘)", value=datetime.now().strftime('%Y-%m-%d'))
                    proc_period = gr.Textbox(label="유통기한 정보 (자동입력/수동수정)", interactive=True)
                    proc_deadline = gr.Textbox(label="소비기한 (만료일)", interactive=True)
                    add_proc_btn = gr.Button("냉장고에 등록", variant="primary")
                    proc_status = gr.Textbox(label="상태 메시지", interactive=False)

    # Consolidated Inventory Section
    gr.Markdown("--- ")
    gr.Markdown("## ❄️ 현재 냉장고 식품 보관 목록 (소비기한 임박 순 정렬)")
    inventory_table = gr.DataFrame(
        value=update_inventory_view(),
        headers=['ID', '식품명', '분류', '보관시작일', '보관기간', '소비/보관기한'],
        datatype=['str', 'str', 'str', 'str', 'str', 'str'],
        interactive=False
    )

    # Item Deletion Section
    with gr.Row():
        delete_id_input = gr.Textbox(label="삭제할 아이템 ID 입력", placeholder="예: e203b707")
        delete_btn = gr.Button("선택 식품 삭제", variant="stop")
        global_status = gr.Textbox(label="글로벌 관리 메시지", interactive=False)

    # --- Event Bindings ---
    search_btn.click(on_search_fresh_food, inputs=fresh_search_input, outputs=fresh_search_results)
    fresh_search_input.change(on_search_fresh_food, inputs=fresh_search_input, outputs=fresh_search_results)
    fresh_search_input.submit(on_search_fresh_food, inputs=fresh_search_input, outputs=fresh_search_results)

    fresh_search_results.change(
        on_select_fresh_food,
        inputs=[fresh_search_results, fresh_start_date],
        outputs=[fresh_name, fresh_period, fresh_deadline]
    )
    add_fresh_btn.click(
        on_add_fresh_food,
        inputs=[fresh_name, fresh_start_date, fresh_period, fresh_deadline],
        outputs=[inventory_table, fresh_name, fresh_status]
    )

    barcode_btn.click(
        on_lookup_barcode,
        inputs=barcode_input,
        outputs=[proc_name, proc_period, proc_deadline, barcode_status]
    )
    add_proc_btn.click(
        on_add_processed_food,
        inputs=[proc_name, proc_start_date, proc_period, proc_deadline],
        outputs=[inventory_table, proc_name, proc_status]
    )

    delete_btn.click(on_delete_item, inputs=delete_id_input, outputs=[inventory_table, global_status])

# Launch the application with public sharing link
demo.launch(
    server_name="0.0.0.0",
    server_port=int(os.environ.get("PORT", 10000)),
    share=False
)
