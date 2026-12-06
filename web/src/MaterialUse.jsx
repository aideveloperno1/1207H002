import React from "react";

export default function MaterialUse({ name, checked, disabled, onChange }) {
  return (
    <label className="material-use">
      <input type="checkbox" aria-label={name + " 추천에 사용"} checked={checked}
        disabled={disabled} onChange={e => onChange(e.target.checked)} />
      추천에 사용
    </label>
  );
}
