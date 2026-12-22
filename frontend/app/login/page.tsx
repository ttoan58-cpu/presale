"use client";

import { useRouter } from "next/navigation";

import { QuickForm } from "@/components/shell";
import { api } from "@/lib/api";

export default function Login() {
  const router = useRouter();
  return (
    <main className="login">
      <h1>Presales Sizing</h1>
      <p className="muted">Đăng nhập bằng tài khoản do quản trị viên cấp.</p>
      <QuickForm
        fields={[
          { name: "email", label: "Email", type: "email", required: true },
          { name: "password", label: "Mật khẩu", type: "password", required: true },
        ]}
        submit="Đăng nhập"
        action={async (values) => {
          await api("auth/login", "POST", values);
          router.push("/");
        }}
      />
    </main>
  );
}
