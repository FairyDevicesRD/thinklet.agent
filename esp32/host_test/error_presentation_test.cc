// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// エラー表示の文言とコードと、再接続のバックオフ(1s → 最大 10s)。
#include "app/error_presentation.h"

#include <gtest/gtest.h>

#include "app/reconnect_backoff.h"

namespace {

using agent::DisconnectReason;
using agent::ErrorFor;
using agent::FormatError;
using agent::ReconnectBackoff;

TEST(ErrorPresentation, DisconnectReasonsHaveDistinctCodes) {
  EXPECT_STREQ(ErrorFor(DisconnectReason::kAuthFailed).code, "E-AUTH");
  EXPECT_STREQ(ErrorFor(DisconnectReason::kReplaced).code, "E-DUP");
  EXPECT_STREQ(ErrorFor(DisconnectReason::kTransport).code, "E-NET");
  EXPECT_STREQ(ErrorFor(DisconnectReason::kServerClose).code, "E-SRV");
}

TEST(ErrorPresentation, FormatsJapaneseAndEnglishWithCode) {
  const auto auth = ErrorFor(DisconnectReason::kAuthFailed);
  EXPECT_EQ(FormatError(auth, true), "認証に失敗しました(E-AUTH)");
  EXPECT_EQ(FormatError(auth, false), "Auth failed (E-AUTH)");
}

TEST(ErrorPresentation, ReplacedAsksToCheckDuplicateDevices) {
  // 同じ MAC アドレスの端末が、複数ないか確認させる
  EXPECT_EQ(FormatError(ErrorFor(DisconnectReason::kReplaced), true),
            "別の端末が同じIDで接続しました(E-DUP)");
}

TEST(ErrorPresentation, ServerErrorCodeIsShownWithItsName) {
  EXPECT_EQ(agent::FormatServerError("live_unavailable", true),
            "サーバーのエラー: live_unavailable(E-SRV)");
  EXPECT_EQ(agent::FormatServerError("bad_request", false), "Server error: bad_request (E-SRV)");
}

TEST(ErrorPresentation, AllJapaneseTextIsInCharset) {
  // フォントの文字セット(ASCII、かな、全角記号、JIS X 0208)に含まれない文字を使わない。
  // 「(」「)」は全角にしない(ASCII)。ここでは、全角の丸括弧が混ざっていないことを確認する。
  for (auto r : {DisconnectReason::kAuthFailed, DisconnectReason::kReplaced,
                 DisconnectReason::kTransport, DisconnectReason::kServerClose}) {
    const std::string s = FormatError(ErrorFor(r), true);
    EXPECT_EQ(s.find("\xEF\xBC\x88"), std::string::npos) << s;  // 全角「（」
  }
}

TEST(ErrorPresentation, ApplicationErrorsHaveDistinctCodes) {
  using agent::AppError;
  EXPECT_STREQ(ErrorFor(AppError::kWifiNotConfigured).code, "E-CFG");
  EXPECT_STREQ(ErrorFor(AppError::kWifiFailed).code, "E-WIFI");
  EXPECT_STREQ(ErrorFor(AppError::kHelloTimeout).code, "E-HELLO");
  EXPECT_STREQ(ErrorFor(AppError::kUnsupportedAudio).code, "E-AUDIO");
  EXPECT_EQ(FormatError(ErrorFor(AppError::kWifiFailed), false),
            "Wi-Fi connection failed (E-WIFI)");
}

TEST(ReconnectBackoff, DoublesFromOneSecondUpToTenSeconds) {
  ReconnectBackoff b;
  EXPECT_EQ(b.NextDelayMs(), 1000u);
  EXPECT_EQ(b.NextDelayMs(), 2000u);
  EXPECT_EQ(b.NextDelayMs(), 4000u);
  EXPECT_EQ(b.NextDelayMs(), 8000u);
  EXPECT_EQ(b.NextDelayMs(), 10000u);
  EXPECT_EQ(b.NextDelayMs(), 10000u);
}

TEST(ReconnectBackoff, ResetStartsOver) {
  ReconnectBackoff b;
  b.NextDelayMs();
  b.NextDelayMs();
  b.Reset();
  EXPECT_EQ(b.NextDelayMs(), 1000u);
}

}  // namespace
