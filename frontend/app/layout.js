import "./globals.css";
import { Alata, Instrument_Sans, Source_Code_Pro } from "next/font/google";

const alata = Alata({
  variable: "--font-display",
  weight: "400",
  subsets: ["latin"],
});

const instrumentSans = Instrument_Sans({
  variable: "--font-body",
  weight: ["400", "500", "600"],
  subsets: ["latin"],
});

const sourceCodePro = Source_Code_Pro({
  variable: "--font-mono",
  weight: "500",
  subsets: ["latin"],
});

export const metadata = {
  title: "Called It | Prediction Dashboard",
  description:
    "Log esports predictions, challenge your calls, and track your accuracy over time.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body className={`${alata.variable} ${instrumentSans.variable} ${sourceCodePro.variable}`}>
        {children}
      </body>
    </html>
  );
}
