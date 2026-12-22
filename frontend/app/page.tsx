"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { type FormField, QuickForm, useLoad, useUser } from "@/components/shell";
import { api, date, type Project } from "@/lib/api";

const FIELDS: FormField[] = [
  { name: "name", label: "Tên dự án", required: true },
  { name: "customer", label: "Khách hàng" },
  { name: "end_user", label: "Đơn vị sử dụng" },
  { name: "integrator", label: "Đơn vị tích hợp" },
];

export default function Projects() {
  const { canEdit } = useUser();
  const router = useRouter();
  const [archived, setArchived] = useState(false);
  const [adding, setAdding] = useState(false);
  const { data, error } = useLoad<Project[]>(`projects?archived=${archived}`);

  return (
    <>
      <div className="head">
        <h1>{archived ? "Dự án đã lưu trữ" : "Dự án"}</h1>
        <button className="plain" onClick={() => setArchived(!archived)}>
          {archived ? "Xem dự án đang làm" : "Xem dự án đã lưu trữ"}
        </button>
        {canEdit && !adding && <button onClick={() => setAdding(true)}>Tạo dự án</button>}
      </div>
      {adding && (
        <section className="card">
          <QuickForm
            fields={FIELDS}
            submit="Tạo dự án"
            onCancel={() => setAdding(false)}
            action={async (values) => router.push(`/projects/${(await api<Project>("projects", "POST", values)).id}`)}
          />
        </section>
      )}
      {error && <p className="notice error">{error}</p>}
      {data?.length === 0 && (
        <p className="empty">{archived ? "Chưa có dự án nào được lưu trữ." : canEdit ? "Chưa có dự án. Bấm Tạo dự án để bắt đầu." : "Bạn chưa được thêm vào dự án nào."}</p>
      )}
      <ul className="projects">
        {data?.map((project) => (
          <li key={project.id}>
            <Link href={`/projects/${project.id}`}>
              <strong>{project.name}</strong>
              <span>{project.customer || "Chưa ghi khách hàng"}</span>
              <small className="muted">Tạo {date(project.created_at)}</small>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
