"""このファイルを data/plugins に置き、GUI で確認・登録してください。"""

from decimal import Decimal
from typing import Annotated

from layerflow import tool


@tool(
    name="売上集計",
    description="税抜金額の配列から件数、税抜合計、税込合計を計算します。",
    category="データ集計",
    version="1",
    schedulable=True,
    allow_ai=False,
    timeout=30,
)
def sales_summary(
    amounts: Annotated[list[float], "税抜金額の配列（例　[1000, 2500, 3000]）"],
    tax_rate: Annotated[float, "税率（10% は 0.1）"] = 0.1,
    include_tax: Annotated[bool, "税込合計も計算する"] = True,
) -> dict:
    if not 0 <= tax_rate <= 1:
        raise ValueError("税率は 0 から 1 の範囲で入力してください。")
    total = sum((Decimal(str(amount)) for amount in amounts), Decimal(0))
    result = {"count": len(amounts), "subtotal": float(total)}
    if include_tax:
        result["total_with_tax"] = float(total * (1 + Decimal(str(tax_rate))))
    return result
