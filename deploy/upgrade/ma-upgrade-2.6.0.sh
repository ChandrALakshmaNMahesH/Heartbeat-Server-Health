#!/bin/bash
# Modern Algos Heartbeat Platform: in-place upgrade 2.5.1 -> 2.6.0 (one script, no S3, no reinstall).
# Applies the 2.6.0 source diff to the existing release, rebuilds the web page on this server,
# validates, restarts ONLY ma-heartbeat-api / ma-heartbeat-worker, and rolls back automatically on failure.
# Never touches: the SQLite database, .env, users/brokers/history, Elasticsearch, Prometheus, Grafana,
# the Grafana Emailer, nginx, AWS. Nothing is installed system-wide (npm packages go to a temp folder).
set -uo pipefail
BASE=/opt/modern-algos-heartbeat-platform
TS=$(date +%Y%m%d-%H%M%S)
WORK=/tmp/ma-upgrade-2.6.0-$TS
LOG=$BASE/logs/upgrade-2.6.0-$TS.log
step() { printf '\n==> %s\n' "$*"; }
ok()   { printf '    OK  %s\n' "$*"; }
die()  { printf '\n    STOPPED: %s\n    Nothing on the server was changed.\n' "$*"; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 1; }
mkdir -p "$BASE/logs" && exec > >(tee -a "$LOG") 2>&1
trap 'rm -rf "$WORK"' EXIT

step "1/8 Pre-upgrade checks (read-only)"
[ -L "$BASE/current" ] || die "$BASE/current not found"
CUR=$(readlink -f "$BASE/current"); PY="$CUR/venv/bin/python"
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$CUR/backend/app/__init__.py")
case "$VER" in 2.5.1) ok "installed version $VER at $CUR";; 2.6.0) echo "    Already 2.6.0 - nothing to do."; exit 0;; *) die "installed version is '$VER'; this upgrade is for 2.5.1";; esac
[ -x "$PY" ] && ok "Python environment $PY" || die "Python environment $PY not found"
for f in backend/app/main.py frontend/package.json frontend/package-lock.json frontend/src/main.tsx frontend/dist/index.html; do
  [ -f "$CUR/$f" ] || die "missing $CUR/$f"; done; ok "backend and frontend source present"
systemctl is-active --quiet ma-heartbeat-api.service && ok "ma-heartbeat-api running" || die "ma-heartbeat-api is not running; fix that first"
command -v patch >/dev/null || die "the 'patch' tool is missing (sudo apt-get install -y patch)"
if command -v node >/dev/null && command -v npm >/dev/null; then
  NV=$(node -p 'process.versions.node.split(".")[0]'); [ "$NV" -ge 18 ] || die "Node.js $(node --version) is too old; 18 or newer is needed to build the web page"
  ok "Node.js $(node --version), npm $(npm --version)"
else
  die "Node.js/npm are not installed, so the web page cannot be built on this server.
    Options: (a) ask before installing Node.js 20 LTS, or (b) ask Claude for the prebuilt 2.6.0 patch."
fi
timeout 20 npm ping --registry=https://registry.npmjs.org >/dev/null 2>&1 && ok "npm registry reachable" || die "this server cannot reach registry.npmjs.org, so build packages cannot be downloaded (ask Claude for the prebuilt 2.6.0 patch)"
FREE=$(df -Pm /tmp | awk 'NR==2{print $4}'); [ "$FREE" -ge 1024 ] && ok "${FREE} MB free in /tmp" || die "need 1 GB free in /tmp for the build (have ${FREE} MB)"
AVAIL=$(awk '/^MemAvailable:/{print int($2/1024)}' /proc/meminfo); [ "$AVAIL" -ge 450 ] && ok "${AVAIL} MB memory available (the build needs about 400 MB)" || die "only ${AVAIL} MB memory available; the build needs about 400 MB - try again when the server is less busy"

step "2/8 Unpack and verify the 2.6.0 changes"
mkdir -p "$WORK/pay" && base64 -d > "$WORK/pay.tgz" <<'MA_PAYLOAD_END'
H4sIAAAAAAAAA+Rb63LbSHb239VTtLHOFGkR4EWkLrQoW6PROk5s2ZHsnaRUKhkkmiJGIIAFQF2W
ZtX+ygOk8gx5hfzPo8yT5DvduDRAgKK0niRb4XhEEOg+ffr0uXyn+8BoPvvNPy18dno98Y1P8Vtc
t3udnZ3eTqfT28H9nZ2t7jPW++1Ze/ZsFkZmwNizwPOiVe0eev43+jGaN53tlmHZ4/FvNgYt8Ha3
W77+7c5OC7qRW/82bvaesdZvxpHy+X++/rTwTA9mJ8xsDs3RNXetpun7zctL27Wjy0vDv2fDqicb
uq5X9/tdp9XZ1tttvb3H2lv91k6/t2e02q2t7fbW9hbbpNXf2NzcrKZfQWG3tdvqpRTevGF6u4Ff
9OfNmw2madoHz+KByw6dKy9kH2ZOZOs/Bt41D9jfczOIhtyM2AcPw3iB7V6xT44Zjb1gynQWc8J8
fJtX3ACxDbahX17e8CC0Pffykg2Y1jF6Rlvb2Fy6vW20tI0qmZq+3bxpN0MeoNflhJtONFmWb0Wr
EllXtKyS+/bWzu5uu1Luj6PW63W29nY7yhp02402qOOrsy3WIfkEph1y9qNpnfI/zXgY1cbap8Cb
8mjCZyHDreCejU3b4VafzfndaKHV2RgNGK4he7ax+SbwZhEPjCse1bSYQ11yqDVYOJtOzeB+oB3f
ECn5mIE6m+GaTU26xxvMHAVeGLKhUISQ1T6i2Y3Nb+tafWPT4mNmOs5lbvq1wHSveJ+FUYDl/Sfi
tKa1J1odg448H08ORyMehmf0Ay1+4j6kGdYCTNQO+KXPg2nt0+Xp8eFPdfRhv2eu9ycTvVqtzsYm
K/1Ywz47A00olUIRM7+0hqDhQzB9RvJ7a0b8FnPLN6Ln9XpfUrfHTMwAw0bMdlk4MU4PT94en/Wz
0ZdWR5NdpnCMbMiZ5+L/MdPYJoOsNeMXz3ZrKaF6XVIaweBCsHJCzTGsEI8xMl1M/+z48+d3J2/P
Lj8cnhy+Pa4z7mDEecbC0KDuDBbIhsSmNTSEVtSkzdYNLEytniOLdeKXciVrQ8O26gtJLgru1bnx
aBaIaXvxWicLaw2lKBuS84aUUzwZ6B33I5Yp6RfXvIGCmkOHMzOk50sCvLS8W7eGJ4rulhMTanQc
BJhtBa0nmsom/mNlphKqRnImb0HaM7g5SDsboMFu7WgiLEeKlnFzNBEaYIeQImbI0An3a6Y1td2Q
LIeR5Th2GMWmE9YeYxpF3YCGrzaAzK2kn3VNgqUKohcUZK7ZEZ+GWp9UJTeXRE8S/XpcJ9iLB2kG
l4AY4CRum7tVi6mztRWv4FfLFK+cWIniVUWqaRobH4pWK1qWRKwVrauiVnurvbvVqYxaj6e4g0C4
t9tTIldnr0X4QXztpqErXebIi0zncngfcbGA9p/hEAPh6bC+44AcUfyMfgg3RW2ElxOt8jqrISpZ
eXL6Y3r6owj9AjLfWrvVYi9ZrZ1QaAoC0Lt2fZnaQngIEemW3WFqcyUhphG7g0vhK8Ezj84REi/Y
t1gKgXuVBEkRHpl+wCx7FMWeDRjqgdAs/EzR+dgRuR3Hdq+5xSLPIOZFuFCYGYiAI90RTDAwoQth
vU+hPB4NXs12R87MIqCHxqEIhilVZibD3fPIkAN8JAO9JePyXCfhWuEkiYnE65V9w90EUxjpfLP4
i1Hj6FsRev9oOjMuzHKt0JuPu8QTxd35dZ/dGDMfbhWRkiLpdYPdiGCKdRBuEKsWQQbCO2lwCYE9
Co3YZmL+sXLoOV/UDeHaaonXc82piO5r0RKNU0qSAJbDu4XsMoCgLiIts7gvgcEoN48RTUJtHfOU
rMqAnYeiYShni+iD+9Kt0kDJ0MkYaCmEJiJkeK7ZlnZRp65xw4vzfrd1IcdAKO2LSZOE5eKQ6blX
mHUSWvvs/GKRLnd8V1nka07xqKalcDWa+Q6vhV4QcSthIJtATIACIcapZ3TAS7IClyOYCzqDdIM5
5nRoAVMmpixRTar7YjUkrXqdEGh0T8HZvnK9gJ8jBul04yI3znk6uQsS7/zlS1DQlDXApJdluMgm
kaeRCfNcm7nSigRlYBK4ropeJE0yHJBXR76IRRJ7Z/RRvNpSYM25MeGWKFCfkxQvMuekQKy4M0wb
GaIZSOScqJpwUCb72XYRc8Pme9ud3SGO+rSUwES/eEMhbmYCWIURBhX+o26k/uDaJQgFXSKhobl2
0aD5AUlFpjuiyVVp8qKgkOR/G+KKBDmPH1PngDpTnxhDazNfqyv6iGHJI4akTcF5bLzahQSMxBOW
mhKcpWcpl6JBRhDrVEuJCksS01SGpM/Ic+ExZlxRNDCA+cBtRFg8E0m6JDMXXPQlo1qGnFr4hbng
YqGaxXna5IJtDlg79wjt5V3i8tKFvmFaN+RwtYvzNsQ9wDOjJR1PK6dZsYESh6IDvGGDjHkgDY7d
9dldvIj1HI4CCnMjgidhMGqOvKkPr+NGYdMP+NSeTZtJ2vnZHIZGFN4B0Dy2S4ysHtvtd+29nZbe
auMfa7X64p+RbsHmINajSZdiLdzsdtqtHQVrtRot2qlpdwlnbdpTMh42ZyfmDczpmi0kiNUCIIJI
l7mMbnlT7ZXS+HAU2Td2BOf31pwhXiadnNnItrgu+lKHjc3my5fKjs83JpMfugVXyUIYtMhvRCRP
pgQ0AfAQR8S6wV42NzalkbPxzMXQaK9OH3FK5LLQcBjVyKGQVJsj3gg2wR1StfRXnw09z+GmyxZQ
vgOpcV/HDr9jIuTqI4gZHF6Zvt42ehLmcUt3rph/p28x/17cjvhdpJ+3t/w7Ch1upIdYlqHnAJ0g
SoW2YPLFPOXhNdz3le5P9XAWjM0RlwTwm76Rk5hwaHo41VgfFhc/mkL2FpuQD+qrzbXF11fEd2wn
NTmHfWQqmLwZhidwgQNNTCnh/g7yVIfvMMxOg3+1TR3JDXcGWip9+hNqB4kZ7yeaEXkDrakx2pvL
hplD3AtmmZEJ1sLItgaad6NH5pB2h+Sqawf7ib6o/E30LrvVuxprHqQKst+MB6sYPYlNazORdDjY
l4paPn5OKYs87DchWHFdh9QXj/I0fyQN9a6uHL6mn8l3WNPL5DtVJF1bSOR22juP8jHrEMbN3lan
p3qYbgO/6A8lchuxWf7j8b9QcuJPDdIvOAdWNGnHMy0asYbsgb5pCxmGrYstA1hwrO6ONzKdM2QZ
tDmMsPMOVlsDdQolGIDghUbmJi9gTiMzsELtFZzUyCRvk1LKntDqPmYQ2ZFGia/68XhloyQPNuhf
cdKhecPFpG+ySZM7YwlDOU7CjBMkF3V1tOZLYA77hjDPrYBHfYGcsJJ8OuQBHMnLJluhvY55D18f
Nj/JtX8vfpZpbWXDMm2tbFyppXu9rZ0VkfCRBHFzd6/b3s2dVGxT/JM75GlEQzb8gU+9Bl2cEXJs
CJzOTimUnZAm5gIj6W8xdDbYx1nk8EjQeI9li0Qyjx/y/hFNA85+RYTVSyLsjzPbodS502BH/iyO
uA32JRTZxU9wekMzxA0pireBbeHau8KYDfaBu+jxwSM+Tvk44OHk6LaBICySR3Q/m+HJz/bY/jge
N9g/Vwby9fmSvvTIu/ofZjFbDlD20lZvyvwatch1wRodzoBH1F5iscIm3Y9Xrtjl8wTGVdZHPMg6
kdZtb5FTxN9OSzma2W9aNmJL8gs/1AgFvNFj/pBAR6SCjpbRS2GHgBwiWx9BxAQ+RteQm35utHf5
9ILlsISWRVr2AytEvRwnJVhCb4tNqzFydP1eN2eRJwARgEK6mfsAVADRIwrUnnvk2KPrwbxGCIw2
s0gJPvrcrY1N5AH1xcF+pir5mH3e3qW538YXFL0T4LIMHhjyPDnGXM2FZEDybmhExCTfjCYiaxSu
HWx/+1a8l8CIVyqZPPxKZSDkWDhaKgpGEYrkT4qmpsLUmL9FfR2B5cEPqOnJBqP23WQZSzTm64cf
ijMvU+HpEGozdfTzToeGmkY6lJeFPiAolIiuh15gwf85yQV0VV4x39E7Rk9b4mANTQtnwzU1rVpw
3wnAVnNdBWa/C/PfAfjmOG+WqbV6JlPeqq5YzKJeS45ZqlQF+gAV6bHldOyXGSY5vteHPLrlUD+R
iz3OH26X+EN1e38faukeyBPPcL8pfol7KpdJQjW1lhKqO8G/L9U6x5p2ME/2px3uXkWTRUxekYYU
nQAorZ6AKO3dxl7uGJ8+cwfOwbj1AtowF87p9MvJybuTtwKNns5cF7MlPCraITha9/QAABIysQRQ
PZpwIRNtkZt9BUeZK6WzZC3edw6NqekCkWr1JUdQquT4jma+9rRosKzmktrBfgo2HnRsSwspQ5qW
NwGCHTM/WfsSe1AVWAqEjlGK0mBV0hCNnyiFg32Bp54+U9n9h/hYeHmSqllXpgk+pglQ5DixnXyi
tKQkS6hqV5YkVLWtyhF62zs723vVOcLj6HVa3a3dre6ekiJsk/1txwlsBn19X8TQldAybpSDilka
3UiT3Di9SPPclUQzAjm6GOsI6WeDvTv6eHKmkJACkLP/yQwnQw/NSAo5KK9uoa0eX21ZBMHvxQ5b
2rs0P8v1OXZMP+TgejyNkGlNfbU3iDUje6rOU8gJqB6P4gqyYns0CGOY3d1ptDtss7vbaPfi7QcF
qJXHnTsJZqfmnU521G21hMtOYG1JnNrOgd5JW30sHX9nO41I+B2Yyc6gDEaRfTWJcjuAmoK8Jm2V
up8bG3lAElq6NEIxnKX9GIuVX5yFmL4P7yIS0lAcqiRnGxzPMPkpHo1Mx7mXksUSwdeOQqCa0cRQ
ic7jg4KQHN3+ATtkKUqi8z1+5/MRbVpycdqctjaSB5c2RfMbk8q8AMMteL7wFVhUOSRCP338Ga5n
TJE/I0KKAW1SuooDITqXg8Ia+82DhSK4pp9tIpYsocQYwjfeBqYfow2CYkWoQTvBWyoMXYL431kF
2LILJypTbsGi0j7miKCRdtBkCvqMfTqpkMrf45Qoh+m+nxrlyP6fVyRVfIoqLeOi/ZwfbR6sldvP
v0IHd9kVxRP6o488J9Q7UtdYOO3TRZdNrX72dIu9mItKmNCYufIgE8juzlGa9ATAy93qaouvCxXW
0e7WZ9vhzMbkB/P9dB8njyx2ACp2CE8smDh9G8wTMJmHsjTgr3/5d23B4nOEz8RiojZaBmw8YJn4
7oKZIskdzJ9TTRvimFADOrGdhRLVHr5/r9G9588LyJlNsPID7Qz9krqReA8Won8AthTjmcR+Evqt
BjLr9KyGNuv0furR4CNGqIA/QD9ZfZdyQtht508Ik53RpZ3QrMn6J4jKNmGy1dd5ePfxyZAlN4s/
cNoyz7pPPO86JGx+6NvFtuttC24+AREVZSEX60fPuo+xobx9ykN/Cdolsywuc3bmmsaSZn6frx97
1MpCsCssGDJFNryPzSt3/hq70OVz2CIn+TPZeVrzvWCDREY1uTmQtBjRkax8SsLNPT0XlT9UVBOd
0tWFbCfUUdaDK43H8qFY5f1MiAclhevzuDp70WDt3iX0v152sLouYPxfRRvdx6ENijEKTnk6+Chs
IT0WgGzJvZsCBDnMigcLLw00GIUhaQ5Z1ZDBPpkud0IKIdBSKkWc2kgyGCITo8AjFJ2Kz2B8zOXc
Mh4I6oU1LF0+pVKgk4dN6+6VYKDKrZL8cTbmoC/toWgPly3cJRurJfurcTlDZ1Uxg6oyshIhoyOV
oFCgkGjG0hZ45ubX2IuUGzHzsUFSeG0kRWtAHw/vyA1Na3iVbMfFU2vnNwgTZtFUO4hHSQdZKPWp
sUID5Lgzx1na7lzaLc3viC5Bwwp9K/wqxgM2NwxjvJC+CjiMvhapLxzMk6tFYiSDZLtxwfjUj+4H
82rNhhQIPykOCrAxr1MQ5baoe+lKwcnb+SUu34qb0uHVRG+3sMj4U9CRnESWOYuXbqd86WTKdOKl
fgIemcAkVREv70OXOCDpvqfWak9UZclA3krR4sSkouYkqKZl1HGdIlW8FkoVqdSZlWg8tXBMG+kV
TYWKoy1L5CQC2CuzpewrK4fOarZD4eEoliKaG9oi7+ZWeqZqV5QXXbfCRySWL46Hyub267/+W2wy
i6IlLFJdyNbugXKb1UjoYSj/NAi/PrBub/XoVcvuutD9MZC929rp7G0rkL3XbXR22SZ9deMzgxjE
kM/8+mIOr2Yhf6T86StUaSLv0k/cnS4oZNL9r+mPV6JcZUOXmOooK9+JdcOAm5A7eVS3kCviOUqe
UCXPKXLswNoPI3pDpJEU3x2UFPb8w9nHE8M3g5DXSstvjkT9zbdvTJsvtHpJpc18IUp5miko8UtB
wasEDMCKRLEbvWZ1h7aWNCulZMYm4GAL8HGLeRsbm1Icx8vikBSENDZz0jiOH6wWRrEA6SFhHK8n
DPzTc7VG2drcVLJTVxentP7oSBQgCR5lZyDY2k29WJBUKEASZdFqiVIoa5I2cxym8lrN4OZKBo+/
K4PCEhilVXm35o0FppSeN8msZM02K0QHKgwntVt+lcWORIbFqjKs0syKKXkTHR9AF7Uke/pkBia9
OvKKFrGQf0n4TBnmn1ekYvnGxYZsZc7GHpOzpY2HeJhs9Iwh+lrtTpyD3ckXU2lLyOJ0+eX03VGS
7dfoRj0/T0JyDcbpZR552CIUJ+B0mbAqM0OZEw7JETbjoZsv5vQq6yKfJ36N0V95upiOfZ46RDHn
1NDUee9XKPRBLec3VbJEiuqZXUTZFQZBNS65YUUH6Hve6OObi6p0+TsJhcmXEp4P64k7ep7sHi7h
TyQgLRVXFhHYe7mIv/7lPyQ0wMBVGDafmVPFdoo6y2nHB0rkBsTbuIYcIif+5CUnmYkkv1+/ZucX
SjvAm0HSGBrsYLBaLZRnucbMr8fbl0oPMwIQiOQ7ttUdCZidI9j6M3rtEJplwFt5wb2RvInYYEgO
QsOyw2uCc36tZonOVtqifmGE8EU1+D96cMOeD8TSEekbdjBge616xh978nlZBYyPz8sIpez2Gr0W
29xtN3a3C5UN+3IpRKIkFQ9JzELZTl/aUJe/9OTEZ/6cFkhsGQvrh6rVlNOgVVlPaaGJmtyTHm0X
dWefFJMHhXS2h0ynx0xADZi7Hvq2S2nOKRc6rASFVJ0THuvQa8k4TUHMZa0ZFFUcjBX3LkrRukx9
xYgLycmKTZqSxCirJMxeAKYDF7IlczwWhzRik2V5ms8TdY9PEF5nmyJ/Re6bZLqV+eRfk+mqmvrE
TFcl8ddluhl2gGemKsWFkvSqwzw16T1Tkszy7bZDl+Xe+GWjieeFQNS3ExvgKuF0iLgLtRAZqp0Y
ttx6Uw+V18xJ5fPfp3Vzj0tLBaWEMdtNjx1yaalyfFzUWtUWc+yX7vc+dLJXOKPLESw5pItxp3Ia
l7eh9PTtLBFO8yGSogzsyA5GDu+ohGd+SuzLJw2ydzEn73oNiocOD6LPgQ17xM1KXpnOlDHogDYe
paydeHHKlIVrM/daWzzMhix4VIZPI206KO3LIez9HasdffrSYKeHH2iPhmJoPeElC88PcJDXlAqF
6JUfAFQUNyZnAPl5lm1JP/B+VwB4ONDEkU7+Za/P9pRLn1ocBuYoX3CXYOL8GjD6QgCHWrEheBrO
IohLvJU5vy6rYhPOuXZdX8jh/YCHgCWxIxe4/jpf3zf/Kh7pL0Dv62J5SJY7RV/9dl5HKQxN/cIL
dezsvbx4M1v0hBOL+Lqv4i0O5g4iqJTEkjDr9cIcltXl8acNS7rBlrbF51/zMshP5MU8To1o/p5v
juzoXt9uiSmLKf0h7/DZf/0nbBHLhL5zCYTh01+nJVzIK27pPQ9eEzvpePaStSkVwOW7s49nIl2h
13f/u71r3W3byML7u09BCwFKbiTKli9JZVtGmhjYAN20aFIUC8NIZIu21Oi2Eh3HZQTsg+y+3D7J
nsvMcG6kKFtJ04UEtJFMcjjXM+d85ztn0t+jnDAAhc444gM2Djaed/YDyUx0Wrj6/HfKyGesO1Of
hz9e/AZqS4yb3ekYqpzMQymRaC2wSXr2Mcb4lXR2k5xHkc1OlUZgozsc1spnb5H3xgo5bTGpeKd0
Ui+dpx2U9x9mYHm8mNyOf5kWOGH+LkAyzMVQOKfLezFb2H3C0NjX2yO/TLFPCnqE4ajS/nDdDZ8f
ZTd7+HoiKdHrBd8fK8c/0a0ocFmjJUCVMMdTQD+yQDrQThAaQEgNsT2iMvw6AG2ebe1jUcALstYU
2ES5JU4ohw2KpU9soS4Un+E1Z88KLiYfMZtGqvavugJ2m4kYKvgvh9oECBxTHYJ3AtR4V5fgMOq4
5ZwHLxKHtklYDjfVAwsBq7ONUs/JEG0GMrGUtt6x3PxDLtjqlEP5HhXJfiheCDrqHPSgcXqiLtGy
FGwxpjaofHpQwqGqGjyq3sMowWTQO+T6tjkIMlahkIeyASdtgT/mBaI5oiq8QIjk8cKigpRCj6Us
EImxU5dKnLg6viaf0MvEglaA1xQ4raFr9t8YXCP8y4QkFBj29aIRquomFLG05n8SFMIYeAnshR5k
L8IEbbnUonksxtQ0UvKegWbgaoFm6K+pjAs+/spxwTy/Bo439Nq8rXWQMBB4ExEACd5HhsEc4eNg
Dl8WsPiPs/T3BZFyjrOtLbmkz/Cmc3TOjE97g/S4YAdFE+PnBIVMTyodKKmEAAxRKcspGJMxB01o
6skpyGzol1yQ8HvbgVURCrtsqp0wCIZJCuKg5wpD6Ap7qsvwRjDrM0OB5OHDDoSv0cJacjLhiQxW
5e6mvYmSbEG9pYuESrvgTs+wk9sihSfujOkQk5wQMFQX0lnk9+zOza2kzsKmXTjP9L0ZVPlfMK7u
eXeOPig0n7hY80IEXRfV5RCIytXejsGorqna1V55M8DVZH0rVG7LqB16QhVTmGc1d4+vilR34/Et
qw3QCJWQS72XN8Zrzswml7+Ib8SpgYuiiAMop8QTnTWT8djyaF7rS0gUMk9Y8aBVdB3DP7atTCWA
rcwXkejtBCM7KKXXusQAfRiQxItFtDx0rn5rueKumGWlyCZUnqbFYrVgy5YVatlaYgPQi/SxW4iZ
Zf2ZZscOGsZkDs9ri5zV2HLDoa95aZ3kin0mXWfNR1kydpyW/EAk/WnzdwsPFFxCxTNoNqrvLJ0/
1/bdWN528EDrpHodqbTBcoNkiTlVvJ72tFEtFrFmMIdYVXpUZ75n6A/w4l54GMHlXN+Vsd/cHlsL
7ltc3H0w3+LSvhjeW1yFL4H1+kma68J4yynHa8F3dWCiENs1l9tnx3UtqfR1Y7o6wTdy4JP7s8Z3
LQ7t/x+GW0LvrYTfemelOxtPPaijicQWzrc/DwpbuS/WgWPrmO3X1ncr47V6vy311knVYt9vvYW2
97G6sasIYms1di0w2mP0PmejV+OnKavXqpI0e7UycyVK843njnHxfkcSlsQ3ZGgsLSTgTKMTCbbx
SmRvUiNX4XobD1SlehsPrSdI01dwUWzmd3s7u0892Vt3953gzFPCu+puKru1BGzqqmM94C+vYdX0
4cdkelenolqY141wyHrwuvtBpYPT0sItD/JUOl5pgKe8y3i0Ox1oT+F5OpfDAVoiD4kAZRvcdzNd
eXD453T0fYpJ/0cvx9ObtDDWk9K3cO6WPNQzd8vgRi+shSwY9PyI/CEI1nn61gDppVfhEhTUych/
7f1grJV4M9VcDxqK4nhv9PpRSv83lCgaKvjb5CIvT6SPll4jfkHuQRIOII8JKQ9B4WTofIaBpvDI
GNccYOJs7LBj1TlFeJLocTajySwpj3a1Vu7qQa6Gv8jHSs4k6pWP59n5oZlYva135hkI7Y5x0Ey2
qAe723k0q3CeUL548pzgSp2XuU34304HtSq9CJHKHorArfJeRWCLhQOHJIXhvhGpjkwu+s0chMvs
JncL0VCIflViz8zzlztfPn0K+JUSqD/UwdWh4/IR9aaU7jBbSq+LokhdZgjiajI7hUkYhn3hMsKK
9HWkMQqGZ33aao8D48KhuFdbhlEw1u7VLhwGCwk8yuEMh9GhGphwzD+4h1lRYCwDtn6egtwp53pf
UxMU0Zl/CZqzumeMZ7QdB+GkqGOo3VbchdBHE6GLTqLc/PzA5id9jeHyKIzOI4W4nqkbPkQxpoMP
I8N3BztM7weojkfhFeMhCuLhMAeCK8FXqJvr5g1b5+7LXq3yMn0kvS/TbrBe1hvMUsSTeZQobBh7
PqQ1HAVbYObSb+4BigOi37RA7euvjKIF6n4s1QSxcHxNoLfxDJR+IJg/dGedL4r5053fjS/NnMah
5ca4pJTr3t6zpge34T5TJDLW9uQ9vK572x2kKD1CrqOVDZQvg54Qw84b5hzTZsHpLBjtQECTOH4j
X4fVy+LTWbSSLkU2elESrNEa6k4cvC69kmPYpii8lY//Avk/mIn95tu5uTnWZEkoUKAXcDbgU1eD
MYrBTJMMQt4aZkUk8mH7cM8loQCtCpkQyiAvyhZagnmgm9tNn6nbgd5QdCtFAWHOlBeDcv1Zhstn
Sa5gKi8rZ1jQcxIamRUKGd67H4fVKd58EJ2ZwMk4li4ICyOZoxgsA6R+O4fWCe0L1h5Hv4HCVccp
ifHJw8F7PA4SUdgpKMiklcXBK9ByhP9eSCmjTkbKBjluyqh0YieqUhUKcAiXmYCRCyouo1o8/R8b
WSLqyOT1vMKlqNwDHRhU5HInhumGM10YPB3t5AArODP8u3HOtajg6vC+jwxc/UUyXYQo7gfXn12h
EbkhXdRBQSOw3pR7z6UHw3t/uS/FXUP0N+lz9oXX4dxQOcD7g14vGVtERHIW4skbw8SZFiuA415n
icxgcuFNZbKHECPNUUybvtRhXcUxLSekIQu9XmCJxurY/aOMDPtFUOCLeLdA8Yc91TvO0MohDgNp
fo7DhfZnVqsWvg7HS5gOF/4pyq5Cl/roJZkXQcoev2u2ZcysE2vH4Qz1d42nbpBl0cbzwKwZQilK
4N9/PwObvRug24KL+O+//kMRR7e0U5hSzz8H1WRmRcaXa/yIJrP+0G3jCtGN0WCMSs+Tg23VStnm
gpzl0Lhur3OUzvTSLLcHlTNMrlKX1uCjNPjeQ2+yRolWB2VTf01J9o6aab9TehsPSnj6vEW7c7T0
iTd302TpTS+0DX/pzUwto9u8/dlMZx28ir3q73BEmgv6KNNIA32fD1QvZ8bYfp+wfX3wWBCljkSq
Wb5PXqYzmGmPoBQFwuGSp0Id5o75/l5hH7k+wwGysJPG8tRQo56i0Site0dzzeSqLtZZuOZptk7e
X1yrmYh7Z1te4dxLug6FTXMr2aea3Br1oVXlvsosHcsDcabuwj0crhOrICfqpP4Jsaw7ud2jCQil
aimxah17NGtgqBPIyqsG63TfytjspX6MMCynxxTpKSjp+6/yO/QDCcwHvBQm1IBQaHsnI2x6EZiy
b+cpyj4YEFjTl0kfeieZHdd+nKIC0R3WgyS+joM3M9ZQhUTZqUkdhwxhAXCdIN1qoVMYsne6rCAL
omjpFDcU3WHP+xwpHCbSH8YYWTiS/Mk4jkd1hmXO21Bphln50EFkM+KEe0iPzpMhKFUVu/QJbSeP
Mg18UVw0c0bgStA0UXkzTkK7K0XsxTo7kVFH0YmZhAcRF6X+DBYMaJq9qSOa5pVDPgGyB12VJvKu
Q4k/jBHxLBORMAITmnaiR2q1DioK2kHD8POoyfeUlpN5OLaybNoEKBmG7Himly46MhBbvcI+GsOo
apNnRPmkou3NfzHylw5PFGx4cAW1GFdv9ah8dtkZg5FIDrS0p8Ldz8PW3DekWhG884/JDWiFoKne
jAm6lBqryMthZWXOiXxlFq1lzO7QPngQDK81G/YM9qGrWX3naubobmUG0RSahQaHiWqJ50x7g6Ct
h7Bki866YFjAzTdgK8d+u2Vq1XGvLNjiDSjnIJHTK3QC0MHcmBxgrgNFuOgGIAeQCSQHjzIcPdOq
gjm6ky4bVqjws4YNqgYM/MUd3A7L46pOBgGeCo2i8Salg7h1594lWI2EFqWxneSOmjYZ+lgduwXW
CXeyZ+UMB52ji85OHLzE03dBUGONlUUiTi7ldkE9LjrSfGkHR93l8S9yvPqz5ApGM02n83azeQ0t
v0HRMmpOVYthpo5GN+NBetcUu/9bWY3mDORJd56ADsAy9bj29mLYBZMfQd3jGp40fZXMZhiXYz97
1OzCJohnFCbjObaHPJ/f7TxtRTHbX2tvSXMMMvNelTce5JqL6iJP7agJg1U4hC2YhHjAOA2YFi2U
e4lnhFvSwdNYKo1mCMv/ZoYnPxHLsg1z9oLgUuwhNFHx1eyx95fLB1CXV20XqtYzghahNjrkABXB
lXXbn9DCYoKQsfC6vR4utLlKYPbyJ5kYMvkIg4s1wuOxYUEdEWHdpdkXHGjk6MQtsnDz4YzvRsOj
JhbaIa86+xH02rW9u9VzeOIHDDnAco+zbxs5EeCsdiTa0RhMO23s69r5t6yHlXXkXhw8h5cGF93L
90E/mSXYdXWRnIS6RyDU5P2HHcY/MLCLDx1wxKWN09/XuD1U2QbI8x+456VXE++75eKd0qHYMja5
31nsqGsmH7uj6TDRi2ThDqIFNpM7JMBhkRcJ+bbGTqiAV7JzpqfYoEQUAVQlzX3FRz34gSLouxtj
/wClAtlKd4H4kus6FTIta7Ww8zpjIxry/HSvupd5Wku6aVqGWsCCYHU1jWHZG6DF8sPVGG5V+aFd
lKGWC4Uy45hYPqIGHkawuY6sN9jWbyrMBaRV0pf8L27EDtKSHdAhRcgAb80fPMltKgE0GNBFh55Z
BJr7TfzjFUIFivlR88aWJr6j83zyxaVV5l4dxaB0QvaVI15KWLBxyS1JB6GnFOksI7QNBtNZD9YE
cXNewJciZo7lE7YHbpSCRluk6WrEYHe3EdnI3Q3HAlULTjgLLDQ3IJidFb/pLME5BOXZE1FC95in
AEwa+uFGOxUQk6XSo4deIBuyZgP4GZ7wObjGVFnx5XAwpRO5TuJb0CySN1BYiCVGMSzysWQyyWEQ
9B38+YbPrQkVs5eu89Bg9kVkfMGQxpThVNyVe/7hkm5CZzjYKDANP5rrPTCAvialX8QmFvgZtEAq
w8mg9fpqeZ0HuIPIXF0V2b7eZyoQfr3PFWZ33t/dPqjO+V2h7Nb2XutgV/GJ+dDqff+h1Rrp18/1
zY+U1gm5y1m4Kxzl0tUIr4WnMpdQc4MVqLnBitRc7LzWEzx7ufUUj4YrOns5IyopoRywykgRauaB
idpVhtIIQgy0A8e0O6TbUFsM+VXdEf9aqI7sxxNsFgrnzJ3hoaEPRVbAkKHrNEjyljrfcFBz24Ry
5kvOKmrE4y62HI2GERGO0EGHSjOqZjidHXWsajKb3UB4JS6GE9DMH5w/Xt8RX1v7Zn5E59FPUIdb
UMFU+sV8zCOeGjt7T+oHe7C09nfrewWTQ3sFP9hYYNrRr5x6DTV0aNNLedIah4dpc0TdYbL0RMD6
BPsIGjWxpRsWPXoeigTiS2jRRVmbK9OiTeKzkYv53mTnxsPJzo1K5OWGj7xMwkSRl3PKMv19PZRl
KuqPoizTywspy3hZMpTPC7qIXskYVoyZ37E74z6yZ8gvppKDRkFvcnkzAoGCKfNPhwl+/f7uZS9U
ojY6icHAnQyHL8fpBI9YJeqj+X7uczCk1kB69lBWBZ9VIzc3qpCbQ52i/ekT5qtZA9W5UYXqXOXV
qxOfGzbxeUulTgqh83XeM/7UaM/4U2M9q6uvRLFF1GRtRX0harL2xlJqslAo1kJNXrGsEmoylWRS
k80tGgEcRIqSeX7IgctVrsmi/Nxkk4dM8gD/pyzOxgP0Jnmcr0dnWub4MJiJn4EaK7wmaP0p34js
u26qMMs5GKs2mfmis5w3GzwziLZ4n9zMjVzMmUycvhxDM9mxU50bWxmAK6Cu5oXFFvdMz8Bc9SXl
dDPbGYKDaPgYArlC9H6ys0FbDseHQIVmytJM6wWDqORmj/Xzk5YmIMhhl3jf5SzReQ/FhCU7DaaY
mh4IYd6HbfF9Y9saHSeXs4ePbNAi5FH2noykvnRz62byuJl7fa82qVQPYPF4UUxJfCrHLcvpUb52
FPx1CRtob89m/xisnVDKmegzsH6cgVgX18fNrbyEwLP3dL1UnEot+0MIOO7kX4V24zy9PrKNM5sF
xWZZ8m0jP7eV9F9dcYQSpedF2So9J8m4p0ulL8kHX077FjqSk79Yb64GcjRkPoZCiJaAwHnz2XT6
M33zQbK+e3wQrO++Isj1YHv74LudYsi1elmt7f0n+/stA2JFePUx/P8p4UC8nkzYFiMyu7/fyZBJ
QiJD91BmB+qtof4vSoTK/W0A5s/srlpp+f12SXo64oo1s44So9LEkXbmQc4Vm1p0+rNesBYzv0ot
VZA9N/mb3Ib7OfnnzWDG6YFB7vUHw94MFGdybslfIk0nJehcWAem4XnXKlmznWwYZ8LuAc6E3adi
Jmjig6ZVMO2m/eOayPHXRplUA+FJCMNxJgDiF915n5w8FNVjHf9SVEwTlP9me9DTi9PmyyolKbso
L8mYL82OEw2kl+V53J4g1UqQeHBezk/JbBRMj510N5LhxjMFmR54Z3mTcSjnvsLpQl6yljujYsmy
dkYHmsLAHY6s+dfgFHNgsT1GG2oIQv0SnYZ3dbAcP6ByfU2oFf5EX8k4nUdsChKiTAjrYYD6Kdvx
16iFjigxxeKbv2w+m8/ms/lsPpvP5rP5bD6bz+az+Ww+m8/ms/lsPpvP5rP5bD5/ls//AILKbP4A
yAAA
MA_PAYLOAD_END
echo "9e9f357607d47927a5e445eae1f4a6458e7f3291b21b6f29d36bff0d805019df  $WORK/pay.tgz" | sha256sum -c --status - || die "the pasted text is incomplete or damaged (checksum mismatch) - paste the whole script again"
tar xzf "$WORK/pay.tgz" -C "$WORK/pay" && ok "change set verified (sha256)"

step "3/8 Prepare and validate 2.6.0 in a staging copy (the running app is not touched yet)"
ST="$WORK/stage"; mkdir -p "$ST/backend" "$ST/frontend"
cp -a "$CUR/backend/app" "$ST/backend/app"
tar -C "$CUR/frontend" --exclude=./node_modules --exclude=./dist -cf - . | tar -C "$ST/frontend" -xf -
find "$ST" -name '*.bak-*' -delete
for d in v260.diff; do
  patch -p1 -d "$ST" --dry-run -s < "$WORK/pay/$d" >/dev/null || die "the code on this server differs from 2.5.1 ($d does not apply cleanly)"
  patch -p1 -d "$ST" -s < "$WORK/pay/$d" || die "applying $d failed"
done
[ "$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ST/backend/app/__init__.py")" = 2.6.0 ] && ok "diff applied (12 files)" || die "version check after patching failed"
"$PY" -m compileall -q "$ST/backend/app" >/dev/null || die "Python syntax check failed"
( cd "$ST/backend" && ENV_FILE="$BASE/.env" "$PY" -c "import app.main" ) || die "the new backend does not import"
find "$ST/backend/app" -name __pycache__ -prune -exec rm -rf {} +
ok "backend: syntax and import check passed"

step "4/8 Build the web page (npm packages go to the temporary folder only)"
# Hard memory cap: if the build ever needs more, only the build stops - never Elasticsearch or other services.
LIM=(); if command -v systemd-run >/dev/null; then LIM=(systemd-run --quiet --scope -p MemoryMax=600M -p MemorySwapMax=0 --); ok "build limited to 600 MB memory, low CPU priority"; fi
export NODE_OPTIONS=--max-old-space-size=512
( cd "$ST/frontend" && "${LIM[@]}" nice -n 10 npm ci --no-audit --no-fund --loglevel=error && "${LIM[@]}" nice -n 10 npm run build --silent ) || die "the web page build failed or ran out of its memory limit (see $LOG)"
unset NODE_OPTIONS
[ -f "$ST/frontend/dist/index.html" ] && ls "$ST/frontend/dist/assets/" | grep -q '^ServerSetupPage-' && ls "$ST/frontend/dist/assets/" | grep -q '^OverviewServerHealthPage-' || die "build output incomplete"
ok "web page built ($(du -sh "$ST/frontend/dist" | cut -f1))"

step "5/8 Backup (database copy + current code and web page)"
BK="$BASE/backups/upgrade-2.6.0-$TS"; mkdir -p "$BK"
if [ -x "$CUR/deploy/scripts/backup.sh" ]; then bash "$CUR/deploy/scripts/backup.sh" pre-2.6.0 >/dev/null 2>&1 && ok "database backup made by backup.sh" || echo "    note: backup.sh did not finish; the database is not changed by this upgrade anyway"; fi
tar -C "$CUR" -czf "$BK/before.tgz" backend/app frontend/src frontend/dist || die "could not write the backup"
echo "$CUR" > "$BK/release_path"
cat > "$BK/rollback.sh" <<'RB'
#!/bin/bash
# Restore the code and web page saved before the 2.6.0 upgrade, then restart the platform's two services.
set -e; BK=$(cd "$(dirname "$0")" && pwd); CUR=$(cat "$BK/release_path")
rm -rf "$CUR/backend/app" "$CUR/frontend/src" "$CUR/frontend/dist"
tar -C "$CUR" -xzf "$BK/before.tgz"
systemctl restart ma-heartbeat-api.service ma-heartbeat-worker.service
echo "Rolled back to $(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$CUR/backend/app/__init__.py")"
RB
chmod +x "$BK/rollback.sh"; ok "saved in $BK"

step "6/8 Install 2.6.0 into $CUR"
rollback() { echo "    $1 - restoring the previous version..."; bash "$BK/rollback.sh"; echo "    Previous version restored. Details: $LOG"; exit 1; }
rm -rf "$CUR/backend/app.new" "$CUR/frontend/src.new" "$CUR/frontend/dist.new"
cp -a "$ST/backend/app" "$CUR/backend/app.new"; cp -a "$ST/frontend/src" "$CUR/frontend/src.new"; cp -a "$ST/frontend/dist" "$CUR/frontend/dist.new"
for p in backend/app frontend/src frontend/dist; do chown -R root:root "$CUR/$p.new"; chmod -R a+rX,go-w "$CUR/$p.new"; done
for p in backend/app frontend/src frontend/dist; do rm -rf "$CUR/$p.old"; mv "$CUR/$p" "$CUR/$p.old" && mv "$CUR/$p.new" "$CUR/$p"; done
for p in backend/app frontend/src frontend/dist; do rm -rf "$CUR/$p.old"; done
ok "files in place"

step "7/8 Restart only ma-heartbeat-api and ma-heartbeat-worker"
systemctl restart ma-heartbeat-api.service ma-heartbeat-worker.service || rollback "restart failed"
H=""; for i in $(seq 1 40); do H=$(curl -s --max-time 3 http://127.0.0.1:8090/api/v1/health || true); echo "$H" | grep -q '"ok"' && break; sleep 1; done
echo "$H" | grep -q '"ok"' || rollback "the platform did not report healthy"
ok "health check passed"
[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8090/api/v1/server-health)" = 401 ] && ok "Overview Server Health API present (asks for login)" || rollback "Overview Server Health API missing"
curl -s --max-time 5 http://127.0.0.1:8090/ | grep -qi '<div id="root"' && ok "web page served" || rollback "web page not served"
sleep 3; systemctl is-active --quiet ma-heartbeat-worker.service && ok "monitoring worker running" || rollback "monitoring worker not running"

step "8/8 Prometheus connection (read-only check)"
PURL=$(grep -E '^PROMETHEUS_URL=' "$BASE/.env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' || true); PURL=${PURL:-http://127.0.0.1:9090}
if curl -s --max-time 5 "$PURL/api/v1/query?query=up" | grep -q '"success"'; then
  N=$(curl -s --max-time 5 -G "$PURL/api/v1/query" --data-urlencode 'query=count(windows_cs_physical_memory_bytes or windows_memory_physical_total_bytes or node_memory_MemTotal_bytes)' | grep -o '"value":\[[^]]*' | grep -o '"[0-9]*"$' | tr -d '"')
  ok "Prometheus answers at $PURL (servers with exporter metrics: ${N:-0})"
else
  echo "    NOTE: Prometheus did not answer at $PURL. Heartbeat works as before. For Server Health add"
  echo "          PROMETHEUS_URL=http://<address>:9090 to $BASE/.env and run: sudo systemctl restart ma-heartbeat-api"
fi

printf '\n    UPGRADE COMPLETE: version %s\n' "$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$CUR/backend/app/__init__.py")"
echo "    Next: refresh the browser. New: Overview -> Server Health, and Server Health Setup in the sidebar."
echo "    Undo at any time: sudo bash $BK/rollback.sh"
echo "    Log: $LOG"
