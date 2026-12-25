/// <reference types="vite/client" />
import "react";

declare module "react" {
  // Atributos del estándar que los tipos de React todavía no traen.
  interface HTMLAttributes<T> {
    focusgroup?: string;
    interestfor?: string;
  }
  interface ButtonHTMLAttributes<T> {
    command?: string;
    commandfor?: string;
  }
}
