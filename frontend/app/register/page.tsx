import Link from "next/link";
import AuthFrame from "@/components/AuthFrame";

export default function RegisterPage() {
  return (
    <AuthFrame>
      <div className="card auth-card">
        <h2>Accounts are created by IT</h2>
        <p>
          For security, PartsDesk accounts cannot be created here. Ask the IT department to add you. You will get an
          e-mail with a link to choose your own password.
        </p>
        <Link href="/login">Back to log in</Link>
      </div>
    </AuthFrame>
  );
}
