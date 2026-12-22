"use client";

import { useState } from "react";

import { QuickForm, useLoad, useUser } from "@/components/shell";
import { api, message, ROLES, type Role, type User } from "@/lib/api";

export default function Users() {
  const { user: me } = useUser();
  const { data, error, reload } = useLoad<User[]>("users");
  const [failed, setFailed] = useState("");

  const update = (user: User, change: { role?: Role; active?: boolean }) =>
    api(`users/${user.id}`, "PATCH", change)
      .then(() => setFailed(""), (e) => setFailed(message(e)))
      .then(reload);

  return (
    <>
      <h1>Tài khoản</h1>
      {(error || failed) && <p className="notice error">{error || failed}</p>}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Tên</th>
              <th>Email</th>
              <th>Vai trò</th>
              <th>Trạng thái</th>
            </tr>
          </thead>
          <tbody>
            {data?.map((user) => (
              <tr key={user.id}>
                <td>{user.name}</td>
                <td>{user.email}</td>
                <td>
                  <select aria-label={`Vai trò của ${user.name}`} value={user.role} disabled={user.id === me.id} onChange={(e) => update(user, { role: e.target.value as Role })}>
                    {Object.entries(ROLES).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  {user.active ? "Đang dùng" : "Đã khoá"}{" "}
                  {user.id !== me.id && (
                    <button className="plain" onClick={() => update(user, { active: !user.active })}>
                      {user.active ? "Khoá" : "Mở khoá"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <section className="card">
        <h2>Thêm tài khoản</h2>
        <QuickForm
          fields={[
            { name: "name", label: "Tên", required: true },
            { name: "email", label: "Email", type: "email", required: true },
            { name: "role", label: "Vai trò", options: ROLES },
            { name: "password", label: "Mật khẩu ban đầu", type: "password", required: true, hint: "Từ 12 ký tự" },
          ]}
          initial={{ role: "engineer" }}
          submit="Thêm tài khoản"
          action={async (values) => {
            await api("users", "POST", values);
            await reload();
          }}
        />
      </section>
    </>
  );
}
