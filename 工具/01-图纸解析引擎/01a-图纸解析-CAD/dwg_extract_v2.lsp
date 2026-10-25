; ============================================================
; dwg_extract_v2.lsp — 升级版DWG文本提取脚本
; 功能：
;   1. 排除图框图层（TITLE_BLOCK/BORDER/图框等）
;   2. 提取 TEXT/MTEXT/DIMENSION/ATTRIB 四种实体
;   3. 每条输出：实体类型|图层名|x坐标,y坐标|文本内容
;   4. 按DWG文件名独立输出，路径可配置
;   5. 输出到 _图纸解析/{项目名}/_raw/ 目录
; ============================================================

; ========== 配置区 ==========
; 可通过命令行参数覆盖：accoreconsole /i <图纸.dwg> /s run_extract_v2.scr
; 默认输出到当前目录下的 _raw/
(if (not *output-dir*)
  (setq *output-dir* (strcat (getvar "dwgpname") "/../_raw/"))
)
(setq *exclude-layers* '("TITLE_BLOCK" "BORDER" "图框" "图签" "标题栏" "审核栏" "会签栏"))

; ========== 工具函数 ==========

; 判断图层是否在排除列表中
(defun is-excluded (lay)
  (foreach x *exclude-layers*
    (if (wcmatch (strcase lay) (strcat "*" (strcase x) "*"))
      (return T)
    )
  )
  nil
)

; 安全获取实体属性（防止nil报错）
(defun safe-get (el code)
  (cdr (assoc code el))
)

; 获取ATTRIB实体的标签和值
(defun get-attrib-info (e / el tag val pt lay)
  (setq el (entget e))
  (setq tag (safe-get el 2))   ; 标签
  (setq val (safe-get el 1))   ; 值
  (setq pt (safe-get el 10))   ; 插入点
  (setq lay (safe-get el 8))   ; 图层
  (list tag val pt lay)
)

; 递归获取块内属性（支持嵌套块）
(defun get-block-attribs (blk / blk-def e el type tag val pt lay results)
  (setq blk-def (tblobjname "BLOCK" (cdr (assoc 2 (entget blk)))))
  (setq e (entnext blk-def))
  (while e
    (setq el (entget e))
    (setq type (cdr (assoc 0 el)))
    (cond
      ((= type "ATTRIB")
        (setq tag (safe-get el 2))
        (setq val (safe-get el 1))
        (setq pt (safe-get el 10))
        (setq lay (safe-get el 8))
        (setq results (cons (list "ATTRIB" lay 
          (strcat (rtos (car pt) 2 1) "," (rtos (cadr pt) 2 1))
          (strcat "[" tag "]" val)) results))
      )
      ((= type "INSERT")
        ; 递归嵌套块
        (setq nested (get-block-attribs e))
        (setq results (append nested results))
      )
    )
    (setq e (entnext e))
  )
  results
)

; ========== 主提取函数 ==========

(defun extract-all (dwg-path / f out-path ents i e el type lay txt pt attribs)

  ; 构造输出路径：输出目录 + DWG文件名_extract.txt
  (setq fname (vl-filename-base dwg-path))
  (setq out-path (strcat *output-dir* fname "_extract.txt"))
  
  ; 确保输出目录存在
  (vl-mkdir *output-dir*)
  
  (setq f (open out-path "w"))
  (write-line (strcat "=== EXTRACT: " dwg-path " ===") f)
  (write-line (strcat "=== OUTPUT: " out-path " ===") f)
  (write-line (strcat "=== TIME: " (menucmd "M=$(edtime,$(getvar,date),YYYY-MO-DD HH:MM:SS)")) f)
  (write-line (strcat "=== EXCLUDED LAYERS: " (vl-princ-to-string *exclude-layers*)) f)
  (write-line "" f)
  
  ; ---- 1. 提取 TEXT / MTEXT ----
  (write-line "=== SECTION:TEXT ===" f)
  (if (setq ss (ssget "X" '((0 . "TEXT,MTEXT"))))
    (progn
      (setq i 0)
      (repeat (sslength ss)
        (setq e (ssname ss i))
        (setq el (entget e))
        (setq type (cdr (assoc 0 el)))
        (setq lay (safe-get el 8))
        (setq txt (safe-get el 1))
        (setq pt (safe-get el 10))
        
        ; 跳过排除图层和空文本
        (if (and (not (is-excluded lay)) txt (/= txt ""))
          (write-line (strcat type "|" lay "|" 
            (rtos (car pt) 2 1) "," (rtos (cadr pt) 2 1) "|" 
            txt) f)
        )
        (setq i (1+ i))
      )
    )
  )
  
  ; ---- 2. 提取 DIMENSION（尺寸标注）----
  (write-line "" f)
  (write-line "=== SECTION:DIMENSION ===" f)
  (if (setq ss (ssget "X" '((0 . "DIMENSION"))))
    (progn
      (setq i 0)
      (repeat (sslength ss)
        (setq e (ssname ss i))
        (setq el (entget e))
        (setq lay (safe-get el 8))
        (setq txt (safe-get el 1))
        (setq pt (safe-get el 10))
        
        ; 获取测量值（实际尺寸）
        (setq meas (safe-get el 42))
        
        (if (not (is-excluded lay))
          (progn
            (if (and txt (/= txt ""))
              (write-line (strcat "DIMENSION|" lay "|"
                (rtos (car pt) 2 1) "," (rtos (cadr pt) 2 1) "|"
                txt) f)
            )
            ; 如果有测量值，单独输出
            (if meas
              (write-line (strcat "DIM_MEAS|" lay "|"
                (rtos (car pt) 2 1) "," (rtos (cadr pt) 2 1) "|"
                (rtos meas 2 1)) f)
            )
          )
        )
        (setq i (1+ i))
      )
    )
  )
  
  ; ---- 3. 提取 ATTRIB（属性块中的标签-值对）----
  (write-line "" f)
  (write-line "=== SECTION:ATTRIB ===" f)
  (if (setq ss (ssget "X" '((0 . "INSERT"))))
    (progn
      (setq i 0)
      (repeat (sslength ss)
        (setq e (ssname ss i))
        (setq attribs (get-block-attribs e))
        (foreach a attribs
          (apply '(lambda (type lay pos txt)
            (write-line (strcat type "|" lay "|" pos "|" txt) f)
          ) a)
        )
        (setq i (1+ i))
      )
    )
  )
  
  ; ---- 4. 提取图块名称（用于设备/构件识别）----
  (write-line "" f)
  (write-line "=== SECTION:BLOCK ===" f)
  (if (setq ss (ssget "X" '((0 . "INSERT"))))
    (progn
      (setq i 0)
      (setq seen '())
      (repeat (sslength ss)
        (setq e (ssname ss i))
        (setq el (entget e))
        (setq blk-name (safe-get el 2))
        (setq pt (safe-get el 10))
        (setq lay (safe-get el 8))
        
        ; 跳过排除图层、跳过重复图块名
        (if (and (not (is-excluded lay)) blk-name (not (member blk-name seen)))
          (progn
            (setq seen (cons blk-name seen))
            (write-line (strcat "BLOCK|" lay "|"
              (rtos (car pt) 2 1) "," (rtos (cadr pt) 2 1) "|"
              blk-name) f)
          )
        )
        (setq i (1+ i))
      )
    )
  )
  
  (close f)
  (princ (strcat "\n提取完成: " out-path))
)

; ========== 执行入口 ==========
; 获取当前打开的DWG路径
(setq dwg-path (getvar "DWGNAME"))
(setq dwg-full (strcat (getvar "DWGPREFIX") dwg-path))

(if (/= dwg-path "")
  (extract-all dwg-full)
  (princ "\n错误：未打开DWG文件")
)

(princ)
