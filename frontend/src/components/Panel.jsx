// 제목이 있는 공통 패널 레이아웃 컴포넌트.

import React from "react";
export default function Panel({ title, children, className = '' }) {
  return (
    <section className={`panel ${className}`}>
      {title && <h2 className="panel-title">{title}</h2>}
      {children}
    </section>
  );
}
