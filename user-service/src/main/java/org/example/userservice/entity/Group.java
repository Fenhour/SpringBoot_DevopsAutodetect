package org.example.userservice.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import com.baomidou.mybatisplus.extension.handlers.JacksonTypeHandler;
import lombok.Data;
import java.time.LocalDateTime;
import java.util.Map;

@Data
@TableName(value = "`group`", autoResultMap = true)
public class Group {

    @TableId(type = IdType.AUTO)
    private Long groupId;

    private String name;

    private String description;

    /** 自定义扩展属性（JSON 格式） */
    @TableField(typeHandler = JacksonTypeHandler.class)
    private Map<String, Object> extAttributes;

    private Long creatorUserId;

    private Integer isAdmin;        // 0-普通组, 1-管理员组

    private Integer isDeleted;      // 逻辑删除 0/1

    private LocalDateTime createdAt;
}
