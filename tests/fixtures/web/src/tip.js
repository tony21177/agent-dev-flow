// 小費計算。目前頁面裡自己算了一次,這個檔還沒被用到。
function tipFor(bill, pct) {
  return Math.round(bill * pct / 100);
}
if (typeof module !== 'undefined') { module.exports = { tipFor: tipFor }; }
