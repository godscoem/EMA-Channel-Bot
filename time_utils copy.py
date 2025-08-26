# time_utils.py

import datetime

# 1. 한국 시간대(KST)를 명확하게 정의
# UTC에 9시간을 더한 시간대.
KST = datetime.timezone(datetime.timedelta(hours=9))

def get_utc_now() -> datetime.datetime:
    """
    타임존 정보가 포함된 '현재 UTC 시간'을 반환하는 유일한 함수.
    프로젝트의 모든 '현재 시간'은 이 함수를 통해 호출해야 한다.
    """
    return datetime.datetime.now(datetime.timezone.utc)

def convert_to_kst_str(utc_dt: datetime.datetime) -> str:
    """
    UTC 시간(datetime 객체)을 KST 시간(문자열)으로 변환.
    오직 로깅, 알림 등 '사람이 보는 용도'로만 제한적으로 사용한다.
    """
    if utc_dt.tzinfo is None:
        # 타임존 정보가 없는 naive datetime이라면 UTC로 간주
        utc_dt = utc_dt.replace(tzinfo=datetime.timezone.utc)
        
    kst_dt = utc_dt.astimezone(KST)
    return kst_dt.strftime('%Y-%m-%d %H:%M:%S')